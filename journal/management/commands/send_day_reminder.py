"""
Evening push listing what's left for a Perfect Day.

At most one per user per local day, at or after their chosen time, and none
when every core item is already done. Run by run_verse_scheduler.
    --dry-run   show who would be notified and what it would say
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from journal import habits
from journal.models import Profile
from journal.push import push_configured, send_push


class Command(BaseCommand):
    help = "Push the evening Perfect Day reminder to users whose time has arrived"

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **opts):
        if not push_configured() and not opts["dry_run"]:
            self.stderr.write("VAPID keys are not set — run generate_vapid_keys first.")
            return

        profiles = (Profile.objects
                    .filter(day_reminder=True, user__push_subscriptions__isnull=False)
                    .select_related("user").distinct())
        for profile in profiles:
            today = profile.local_today()
            now   = timezone.localtime(timezone=profile.tzinfo).time()
            if now < profile.day_reminder_time or profile.last_day_reminder_date == today:
                continue

            text = habits.reminder_text(habits.day_summary(profile.user, profile, today))
            if text is None:
                continue
            if opts["dry_run"]:
                self.stdout.write(f"would notify {profile.user.username}: {text}")
                continue

            sent = sum(send_push(sub, "Finish the day", text, url="/today/", tag="perfect-day")
                       for sub in list(profile.user.push_subscriptions.all()))
            if sent:
                profile.last_day_reminder_date = today
                profile.save(update_fields=["last_day_reminder_date"])
            self.stdout.write(f"{profile.user.username}: evening reminder to {sent} device(s)")
