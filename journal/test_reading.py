import json
from datetime import date

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings

from . import habits
from .models import JournalEntry, PlanDay, PlanDayCompletion, Profile, ReadingPlan, ReadingRecord
from .passages import chapters_in
from .tests import PLAIN_STATIC

SOAP = {"scripture": "s", "observation": "o", "application": "a", "prayer": "p"}


class PassageTests(SimpleTestCase):
    def test_references(self):
        cases = {
            "John 3-5": [("JHN", 3), ("JHN", 4), ("JHN", 5)],
            "Psalm 23": [("PSA", 23)],
            "psalms 23": [("PSA", 23)],
            "Psalm 41, 42": [("PSA", 41), ("PSA", 42)],
            "John 3:16-21": [("JHN", 3)],
            "John 3:16, 18": [("JHN", 3)],
            "John 3:16-18, 20-21": [("JHN", 3)],
            "Matthew 21: 12-17 | Matthew 24: 1-8": [("MAT", 21), ("MAT", 24)],
            "Exodus 11:1-12:20 | Luke 14": [("EXO", 11), ("EXO", 12), ("LUK", 14)],
            "2 Samuel 5:11-6:23; 1 Chronicles 13-14": [("2SA", 5), ("2SA", 6), ("1CH", 13), ("1CH", 14)],
            "Genesis 1 and John 1": [("GEN", 1), ("JHN", 1)],
            "1 John 2": [("1JN", 2)],
            "1John 2": [("1JN", 2)],
            "Song of Songs 2": [("SNG", 2)],
            "2 John; Jude 3": [("2JN", 1), ("JUD", 1)],
            "Psalm 23–24": [("PSA", 23), ("PSA", 24)],
            "John": [], "John 99": [], "John 20-99": [("JHN", 20), ("JHN", 21)],
            "Something else 4": [], "": [], None: [],
        }
        for ref, want in cases.items():
            with self.subTest(ref=ref):
                self.assertEqual(chapters_in(ref), want)

    def test_plans_can_name_a_whole_book(self):
        self.assertEqual(chapters_in("Ruth; Titus 2", whole_books=True),
                         [("RUT", 1), ("RUT", 2), ("RUT", 3), ("RUT", 4), ("TIT", 2)])


@override_settings(STORAGES=PLAIN_STATIC)
class ReadingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("reader", password="pw-for-tests-only")
        self.client.force_login(self.user)
        self.profile = Profile.objects.create(user=self.user, timezone="America/Chicago")
        self.today = self.profile.local_today()
        plan = ReadingPlan.objects.create(name="P")
        self.pd = PlanDay.objects.create(plan=plan, day_number=1, passages="Genesis 1-2 | Psalm 1", key_verse_ref="")
        self.profile.reading_plan, self.profile.plan_start_date = plan, self.today
        self.profile.save()

    def read(self):
        return set(ReadingRecord.objects.values_list("book_id", "chapter"))

    def delete(self, day):
        self.client.post(f"/journal/entry/{day}/", {"action": "delete"})

    def bible_done(self):
        rows = habits.day_summary(self.user, self.profile, self.today)["core"]
        return next(r.done for r in rows if r.item.auto_source == "bible")

    def test_plan_entry_marks_chapters_and_delete_undoes_everything(self):
        self.client.post("/journal/today/", SOAP)
        self.assertEqual(self.read(), {("GEN", 1), ("GEN", 2), ("PSA", 1)})
        self.assertTrue(self.bible_done())
        self.delete(self.today)
        self.assertFalse(JournalEntry.objects.exists() or PlanDayCompletion.objects.exists())
        self.assertEqual(self.read(), set())
        self.assertFalse(self.bible_done())

    def test_delete_keeps_what_was_marked_by_hand(self):
        self.client.post("/schedule/mark/", {"plan_day_id": self.pd.pk, "action": "mark"})
        self.client.post("/mark-read/", {"book_id": "GEN", "chapter": 1})
        self.client.post("/journal/today/", SOAP)
        self.delete(self.today)
        self.assertEqual(PlanDayCompletion.objects.count(), 1)
        self.assertEqual(self.read(), {("GEN", 1)})

    def test_export(self):
        self.client.post("/journal/today/", SOAP)
        other = User.objects.create_user("someone", password="pw-for-tests-only")
        JournalEntry.objects.create(user=other, entry_date=self.today, journal_type="free", **SOAP)
        res = self.client.get("/export/")
        self.assertIn("attachment", res["Content-Disposition"])
        self.assertIn("no-store", res["Cache-Control"])
        data = json.loads(res.content)
        self.assertEqual([e["date"] for e in data["journal_entries"]], [str(self.today)])
        self.assertEqual((len(data["chapters_read"]), len(data["plan_days_completed"])), (3, 1))
        done = {i["name"] for i in data["perfect_days"][0]["items"] if i["done"]}
        self.assertEqual(done, {"Bible reading", "Journal"})  # automatic credit is included
        self.client.logout()
        self.assertEqual(self.client.get("/export/").status_code, 302)

    def test_command_app_link(self):
        with override_settings(COMMAND_APP_URL=""):
            self.assertNotContains(self.client.get("/today/"), "Command App")
        with override_settings(COMMAND_APP_URL="https://example.com/x"):
            self.assertContains(self.client.get("/today/"), 'href="https://example.com/x"')
        self.assertContains(self.client.get("/journal/history/"), 'id="save-copy"')

    def test_delete_keeps_what_another_entry_covers(self):
        first, second = date(2026, 1, 1), date(2026, 1, 2)
        for day in (first, second):
            self.client.post(f"/journal/entry/{day}/",
                             {**SOAP, "entry_date": str(day), "plan_day_id": self.pd.pk})
        self.assertEqual(set(ReadingRecord.objects.values_list("date_read", flat=True)), {first})
        self.delete(first)
        self.assertEqual(PlanDayCompletion.objects.get().journal_entry.entry_date, second)
        self.assertEqual(self.read(), {("GEN", 1), ("GEN", 2), ("PSA", 1)})
