import json
from datetime import date, datetime, time, timedelta, timezone as dt_tz
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings

from . import habits
from .models import (
    CleaningZone, HabitCheck, HabitItem, JournalEntry, PlanDay, PlanDayCompletion,
    Profile, PushSubscription, ReadingPlan,
)
from .tests import PLAIN_STATIC

D = date(2026, 12, 30)
NOON_CST  = datetime(2026, 12, 30, 18, 0, tzinfo=dt_tz.utc)
NIGHT_CST = datetime(2026, 12, 31, 3, 0, tzinfo=dt_tz.utc)   # 9pm on the 30th in Texas
SOAP = {"scripture": "s", "observation": "o", "application": "a", "prayer": "p"}


@override_settings(STORAGES=PLAIN_STATIC, VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv")
class DayTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("reader", password="pw-for-tests-only")
        self.client.force_login(self.user)
        self.profile = Profile.objects.create(user=self.user, timezone="America/Chicago")
        self.at(NOON_CST)

    def at(self, when):
        if getattr(self, "clock", None):
            self.clock.stop()
        self.clock = mock.patch("django.utils.timezone.now", return_value=when)
        self.clock.start()

    def tearDown(self):
        self.clock.stop()

    def summary(self, day=D):
        return habits.day_summary(self.user, self.profile, day)

    def toggle(self, name, done=True, day=D):
        item = HabitItem.objects.get(user=self.user, name=name)
        return self.client.post("/day/toggle/", {"item": item.pk, "date": day.isoformat(), "done": int(done)})

    def check(self, *names, day=D):
        HabitCheck.objects.filter(user=self.user, date=day, item__name__in=names).update(checked=True)

    def check_all_core(self, day=D):
        HabitCheck.objects.filter(user=self.user, date=day, is_core=True).update(checked=True)

    # Defaults and scoring

    def test_defaults_total_100_core_points(self):
        s = self.summary()
        self.assertEqual((s["score"]["possible"], len(s["core"]), len(s["bonus"])), (100, 10, 3))
        self.assertEqual(s["score"]["tier"], "empty")
        self.summary()
        self.assertEqual(HabitItem.objects.count(), 13)

    def test_tiers(self):
        self.summary()
        self.check_all_core()
        self.assertEqual(self.summary()["score"]["tier"], "perfect")
        # 80 points without Bible reading isn't a successful day
        HabitCheck.objects.filter(item__name="Bible reading").update(checked=False)
        s = self.summary()["score"]
        self.assertEqual((s["earned"], s["tier"]), (80, "partial"))
        # 80 points with it is
        self.check("Bible reading")
        HabitCheck.objects.filter(item__name__in=["Prayer", "Kitchen reset"]).update(checked=False)
        s = self.summary()["score"]
        self.assertEqual((s["earned"], s["tier"]), (80, "successful"))
        # bonus never lifts the tier
        HabitCheck.objects.filter(item__name="Water").update(checked=False)
        self.check("Focused kid time")
        s = self.summary()["score"]
        self.assertEqual((s["earned"], s["bonus"], s["tier"]), (75, 10, "partial"))

    def test_streak_survives_unfinished_today_and_breaks_on_a_gap(self):
        tiers = {D - timedelta(days=n): t for n, t in
                 enumerate(["empty", "successful", "perfect", "partial", "perfect", "perfect", "perfect"])}
        s = habits.streaks(tiers, D)
        self.assertEqual(s["successful"], {"current": 2, "best": 3})
        self.assertEqual(s["perfect"], {"current": 0, "best": 3})

    # Automatic credit

    def plan(self):
        plan = ReadingPlan.objects.create(name="P")
        days = [PlanDay.objects.create(plan=plan, day_number=n, passages=f"Genesis {n}",
                                       key_verse_ref="Genesis 1:1") for n in (1, 2)]
        self.profile.reading_plan, self.profile.plan_start_date = plan, D
        self.profile.save()
        return days

    def done(self, day=D):
        s = self.summary(day)
        return {r.item.name for r in s["core"] + s["bonus"] if r.done}

    def test_marking_plan_day_read_checks_bible_only(self):
        pd = self.plan()[0]
        self.client.post("/schedule/mark/", {"plan_day_id": pd.pk, "action": "mark"})
        # auto_now_add uses the patched clock
        self.assertEqual(self.done(), {"Bible reading"})

    def test_night_journal_entry_counts_for_the_local_day(self):
        self.plan()
        self.at(NIGHT_CST)
        self.client.post("/journal/today/", SOAP)
        self.assertEqual(JournalEntry.objects.get().entry_date, D)
        self.assertEqual(self.done(), {"Bible reading", "Journal"})

    def test_backfilled_entry_credits_its_own_date_only(self):
        pd = self.plan()[0]
        self.summary(D)
        self.at(NOON_CST + timedelta(days=1))
        self.client.post(f"/journal/entry/{D}/", {**SOAP, "entry_date": str(D), "plan_day_id": pd.pk})
        self.assertEqual(PlanDayCompletion.objects.count(), 1)
        self.assertEqual(self.done(D), {"Bible reading", "Journal"})
        self.assertEqual(self.done(D + timedelta(days=1)), set())

    # Endpoints

    def test_toggle(self):
        self.summary()
        r = self.toggle("Move 1 mile").json()
        self.assertEqual((r["score"]["earned"], r["score"]["tier"]), (15, "partial"))
        self.assertEqual(self.toggle("Move 1 mile", False).json()["score"]["earned"], 0)

    def test_toggle_refusals(self):
        self.summary()
        self.assertEqual(self.toggle("Journal").status_code, 400)
        self.assertEqual(self.toggle("Water", day=D + timedelta(days=1)).status_code, 400)
        self.assertEqual(self.toggle("Water", day=D - timedelta(days=8)).status_code, 400)
        self.assertEqual(self.client.post("/day/toggle/", {"item": "x", "date": str(D)}).status_code, 404)
        self.client.force_login(User.objects.create_user("other", password="pw-for-tests-only"))
        mine = HabitItem.objects.get(user=self.user, name="Water")
        r = self.client.post("/day/toggle/", {"item": mine.pk, "date": str(D), "done": 1})
        self.assertEqual(r.status_code, 404)

    def test_yesterday_can_still_be_checked(self):
        self.summary()
        self.at(NOON_CST + timedelta(days=1))
        self.assertEqual(self.toggle("Screens off").json()["score"]["earned"], 5)

    def test_pages_render(self):
        for url in ("/today/", "/day/", "/day/history/", "/day/history/?month=junk", "/day/settings/",
                    "/day/stretch/", "/day/clean/", "/settings/notifications/", "/progress/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.get("/day/?date=2020-01-01").status_code, 302)

    # Editing the checklist

    def save_item(self, item, **changes):
        data = {"name": item.name, "detail": item.detail, "category": item.category,
                "points": item.points, "is_core": "on", "active": "on", **changes}
        data = {f"i{item.pk}-{k}": v for k, v in data.items() if v is not None}
        return self.client.post("/day/settings/", {"action": "save", "item": item.pk, **data})

    def test_edits_leave_earlier_days_alone(self):
        self.summary()
        self.check_all_core()
        # Two days pass without opening the app, then points change and an item goes off.
        self.at(NOON_CST + timedelta(days=2))
        water, mile = (HabitItem.objects.get(name=n) for n in ("Water", "Move 1 mile"))
        self.assertEqual(self.save_item(water, points=50).status_code, 302)
        self.assertEqual(self.save_item(mile, active=None).status_code, 302)
        self.assertEqual(self.summary(D)["score"]["tier"], "perfect")
        self.assertEqual(self.summary(D + timedelta(days=1))["score"]["possible"], 100)
        self.assertEqual(self.summary(D + timedelta(days=2))["score"]["possible"], 130)

    def test_add_reorder_and_duplicate_name(self):
        self.client.get("/day/settings/")
        new = {"action": "add", "new-name": "Read to kids", "new-category": "family",
               "new-points": 5, "new-is_core": "on", "new-active": "on"}
        self.assertEqual(self.client.post("/day/settings/", new).status_code, 302)
        self.assertEqual(self.summary()["core"][-1].item.name, "Read to kids")
        self.assertContains(self.client.post("/day/settings/", new), "already have an item")
        item = HabitItem.objects.get(name="Journal")
        self.client.post("/day/settings/", {"action": "up", "item": item.pk})
        self.assertEqual(self.summary()["core"][0].item.name, "Journal")

    # Cleaning zones

    def test_zone_weeks(self):
        self.assertEqual(CleaningZone.objects.count(), 5)
        self.assertEqual(habits.zone_week(date(2026, 12, 7)), 1)
        self.assertEqual(habits.zone_week(date(2026, 12, 6)), 5)    # still November's fifth Monday
        self.assertEqual(habits.zone_week(D), 4)

    # Evening reminder

    def test_evening_reminder(self):
        PushSubscription.objects.create(user=self.user, endpoint="https://push.example/a", p256dh="p", auth="a")
        Profile.objects.update(day_reminder=True, day_reminder_time=time(20, 0))
        self.summary()
        self.check("Bible reading", "Journal", "Prayer", "Stretch", "Hygiene", "Water", "Screens off")

        def run():
            with mock.patch("pywebpush.webpush") as wp:
                call_command("send_day_reminder", stdout=mock.MagicMock())
            return wp

        self.assertEqual(run().call_count, 0)  # noon: too early
        self.at(NIGHT_CST)
        body = json.loads(run().call_args.kwargs["data"])["body"]
        self.assertEqual(body, "You're at 65 of 100. Left: Move 1 mile, 15-minute zone clean, Kitchen reset.")
        self.assertEqual(run().call_count, 0)  # once a day

        Profile.objects.update(last_day_reminder_date=None)
        self.check_all_core()
        self.assertEqual(run().call_count, 0)  # nothing left
