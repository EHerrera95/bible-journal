# Bible Journal home server

This PC runs the journal. Tailscale, a private network app, lets your phone reach it
over HTTPS from anywhere. Nothing is opened to the public internet.

## Set up once

1. Install Tailscale on this PC: `winget install --id Tailscale.Tailscale --exact`.
   Open it from the system tray and sign in.
2. Open PowerShell **as Administrator** and run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File "C:\Users\Eric\Desktop\bible-journal\homeserver-setup.ps1"
   ```

   If it shows a link, open it and approve HTTPS. It finishes by printing your address.
3. Install Tailscale on your phone, sign in with the **same account**, and turn it on.
4. Open the address in Safari and log in with your PC journal login. Then tap
   **Share → Add to Home Screen**, open the app from there, and turn on notifications with 🔔.

## Good to know

- **If the page won't load:** check that Tailscale is on (phone and PC) and the PC is on.
- **After code changes**, restart it from an Administrator PowerShell:
  `Stop-ScheduledTask 'Bible Journal Home Server'; Start-ScheduledTask 'Bible Journal Home Server'`
- **Backups:** `backups/` gets a copy at every start and daily, keeping the newest 30.
  They're on this same PC, so copy one to another drive now and then.
- **Log:** `logs/homeserver.log`
- **Secrets:** `.env.home` holds the server's keys. Git ignores it. Don't share it.
- **Shared database:** `runserver` on port 8000 uses the same `db.sqlite3` as the home
  server, so test entries made there show up in your real journal.

## Undo (Administrator PowerShell)

```powershell
Unregister-ScheduledTask 'Bible Journal Home Server' -Confirm:$false
tailscale serve reset
powercfg /change standby-timeout-ac 30
powercfg /change hibernate-timeout-ac 60
```
