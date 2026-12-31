"""
Run Bible Journal on this PC as an always-on home server.

    .venv\\Scripts\\python.exe homeserver.py

Listens only on 127.0.0.1:8010. Tailscale Serve puts HTTPS in front of it, so
only your own signed-in devices can reach it. On each start it backs up the
database, applies migrations, collects static files, then runs the web server
and the notification loop in one process. See HOME_SERVER.md.
"""
import os
import secrets
import sqlite3
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
ENV_FILE = BASE / ".env.home"
BACKUPS = BASE / "backups"
KEEP_BACKUPS = 30
PORT = 8010


def load_env():
    """Read .env.home, creating it with fresh keys the first time."""
    if not ENV_FILE.exists():
        from cryptography.hazmat.primitives.asymmetric import ec
        from journal.management.commands.generate_vapid_keys import b64url
        from cryptography.hazmat.primitives import serialization

        key = ec.generate_private_key(ec.SECP256R1())
        public = key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        private = key.private_numbers().private_value.to_bytes(32, "big")
        ENV_FILE.write_text(
            "# Home server secrets. Never commit or share this file.\n"
            "# PUBLIC_HOST is this PC's Tailscale name, like my-pc.tail1234.ts.net\n"
            "PUBLIC_HOST=\n"
            f"SECRET_KEY={secrets.token_urlsafe(50)}\n"
            f"VAPID_PUBLIC_KEY={b64url(public)}\n"
            f"VAPID_PRIVATE_KEY={b64url(private)}\n",
            encoding="utf-8")

    for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
        name, sep, value = line.partition("=")
        if sep and not line.lstrip().startswith("#"):
            os.environ[name.strip()] = value.strip()

    host = os.environ.get("PUBLIC_HOST", "")
    os.environ["DEBUG"] = "False"
    os.environ["ALLOWED_HOSTS"] = ",".join(h for h in (host, "localhost", "127.0.0.1") if h)
    if host:  # Apple rejects notifications without a real contact address
        os.environ.setdefault("VAPID_SUBJECT", f"https://{host}")
    os.environ["DJANGO_SETTINGS_MODULE"] = "biblejournal.settings"
    return host


def backup():
    """Copy the live SQLite database safely, keeping the newest KEEP_BACKUPS."""
    from django.conf import settings

    source = Path(settings.DATABASES["default"]["NAME"])
    if not source.exists():
        return
    BACKUPS.mkdir(exist_ok=True)
    target = BACKUPS / f"journal-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
    src, dst = sqlite3.connect(source), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    for old in sorted(BACKUPS.glob("journal-*.sqlite3"))[:-KEEP_BACKUPS]:
        old.unlink()
    print(f"Backed up database to {target.name}", flush=True)


def backup_daily():
    while True:
        time.sleep(24 * 60 * 60)
        try:
            backup()
        except Exception as exc:  # keep the server up; try again tomorrow
            print(f"Backup failed: {exc}", flush=True)


def main():
    os.chdir(BASE)
    if "--log" in sys.argv:  # used by the startup task, which has no window
        (BASE / "logs").mkdir(exist_ok=True)
        log = BASE / "logs" / "homeserver.log"
        if log.exists() and log.stat().st_size > 5_000_000:
            log.replace(log.with_suffix(".old.log"))
        sys.stdout = sys.stderr = open(log, "a", encoding="utf-8", buffering=1)

    host = load_env()
    import django
    django.setup()
    from django.core.management import call_command
    from waitress import serve

    backup()
    call_command("migrate", interactive=False, verbosity=1)
    call_command("collectstatic", interactive=False, verbosity=0)

    from biblejournal.wsgi import application

    threading.Thread(target=backup_daily, daemon=True).start()
    threading.Thread(target=call_command, args=("run_verse_scheduler",), daemon=True).start()

    print(f"{datetime.now():%Y-%m-%d %H:%M} Serving on 127.0.0.1:{PORT}, public host: {host or 'not set yet'}",
          flush=True)
    serve(application, host="127.0.0.1", port=PORT, threads=6,
          trusted_proxy="127.0.0.1", trusted_proxy_headers={"x-forwarded-proto", "x-forwarded-for"},
          clear_untrusted_proxy_headers=True)


if __name__ == "__main__":
    main()
