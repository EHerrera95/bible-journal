"""
Perfect Day tracker: default checklist, daily rows, scoring and streaks.

Tiers
  perfect     every core item done
  successful  80%+ of the core points, and Bible reading done
  partial     something done, but not enough
  empty       nothing done
Bonus items are counted separately and never lift the tier.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.db import transaction
from django.urls import reverse

from .models import CleaningZone, HabitCheck, HabitItem, JournalEntry, PlanDayCompletion

SUCCESS_PCT = 80
EDIT_DAYS   = 7   # how far back a day can still be corrected
ONE_DAY     = timedelta(days=1)

TIER_LABELS = {
    "perfect":    "Perfect Day",
    "successful": "Successful Day",
    "partial":    "Partial day",
    "empty":      "Nothing checked yet",
}

# name, detail, category, points, core?, auto source, guide
DEFAULT_ITEMS = [
    ("Bible reading", "Checks itself off with your reading plan or journal", "faith", 20, True, "bible", ""),
    ("Journal", "Checks itself off when you save today's SOAP entry", "faith", 15, True, "journal", ""),
    ("Prayer", "5+ minutes, apart from the SOAP prayer", "faith", 10, True, "", ""),
    ("Move 1 mile", "Walk or run", "movement", 15, True, "", ""),
    ("Stretch", "About 7 minutes, best after the mile", "movement", 5, True, "", "stretch"),
    ("Hygiene", "Brush, floss, shower, skincare", "care", 5, True, "", ""),
    ("15-minute zone clean", "Set the timer, stop when it rings", "home", 10, True, "", "clean"),
    ("Kitchen reset", "Empty, shined sink before bed", "home", 10, True, "", "clean"),
    ("Water", "80+ oz", "care", 5, True, "", ""),
    ("Screens off", "30 minutes before bed", "care", 5, True, "", ""),
    ("Focused kid time", "10 minutes with one of the kids, phone away", "family", 10, False, "", ""),
    ("Ran the mile", "Instead of walking it", "movement", 5, False, "", ""),
    ("Home blessing hour", "Once a week", "home", 10, False, "", "clean"),
]


# ── Daily rows ───────────────────────────────────────────────────────────────

def _row(item, day):
    return HabitCheck(user_id=item.user_id, item=item, date=day,
                      points=item.points, is_core=item.is_core)


def ensure_days(user, today):
    """
    Seed the checklist on first use, then make sure every day up to today has
    its rows. Call before changing any item, so earlier days keep the
    checklist that was in force at the time.
    """
    if not HabitItem.objects.filter(user=user).exists():
        HabitItem.objects.bulk_create([
            HabitItem(user=user, name=n, detail=d, category=c, points=p, is_core=core,
                      auto_source=src, guide=g, sort_order=i)
            for i, (n, d, c, p, core, src, g) in enumerate(DEFAULT_ITEMS)
        ], ignore_conflicts=True)

    last = (HabitCheck.objects.filter(user=user)
            .order_by("-date").values_list("date", flat=True).first())
    if last and last >= today:
        return
    items = list(HabitItem.objects.filter(user=user, active=True))
    day, rows = (last + ONE_DAY if last else today), []
    while day <= today:
        rows += [_row(item, day) for item in items]
        day += ONE_DAY
    HabitCheck.objects.bulk_create(rows, ignore_conflicts=True)


@transaction.atomic
def sync_today(user, today):
    """Bring today's rows in line with the checklist after it was edited."""
    items = {i.pk: i for i in HabitItem.objects.filter(user=user, active=True)}
    rows  = HabitCheck.objects.filter(user=user, date=today)
    rows.exclude(item__in=items).delete()
    have = set()
    for row in rows:
        have.add(row.item_id)
        item = items[row.item_id]
        row.points, row.is_core = item.points, item.is_core
        row.save(update_fields=["points", "is_core"])
    HabitCheck.objects.bulk_create(
        [_row(i, today) for pk, i in items.items() if pk not in have], ignore_conflicts=True)


# ── Automatic credit ─────────────────────────────────────────────────────────

def auto_dates(user, tz, start, end):
    """{source: set of dates} earned from the reading plan and the journal."""
    bible, journal = set(), set()

    for day, plan_day, ref in (JournalEntry.objects
                               .filter(user=user, entry_date__range=(start, end))
                               .values_list("entry_date", "plan_day_id", "passage_ref")):
        journal.add(day)
        if plan_day or ref:
            bible.add(day)

    lo = datetime.combine(start, time.min, tzinfo=tz)
    hi = datetime.combine(end + ONE_DAY, time.min, tzinfo=tz)
    for done_at, entry_day in (PlanDayCompletion.objects
                               .filter(user=user, completed_at__gte=lo, completed_at__lt=hi)
                               .values_list("completed_at", "journal_entry__entry_date")):
        day = done_at.astimezone(tz).date()
        # An entry written up for an earlier date belongs to that date, not to today.
        if entry_day is None or entry_day >= day:
            bible.add(day)

    return {HabitItem.SOURCE_BIBLE: bible, HabitItem.SOURCE_JOURNAL: journal}


# ── Scoring ──────────────────────────────────────────────────────────────────

def score(rows):
    """Score one day's rows (each needs .done set)."""
    core     = [r for r in rows if r.is_core]
    possible = sum(r.points for r in core)
    earned   = sum(r.points for r in core if r.done)
    bonus    = sum(r.points for r in rows if r.done and not r.is_core)
    bible_ok = all(r.done for r in core if r.item.auto_source == HabitItem.SOURCE_BIBLE)

    if core and all(r.done for r in core):
        tier = "perfect"
    elif possible and earned * 100 >= SUCCESS_PCT * possible and bible_ok:
        tier = "successful"
    elif any(r.done for r in rows):
        tier = "partial"
    else:
        tier = "empty"
    return {
        "earned": earned, "possible": possible, "bonus": bonus,
        "pct": earned * 100 // possible if possible else 0,
        "tier": tier, "label": TIER_LABELS[tier],
    }


def load_days(user, tz, start=None, end=None):
    """{date: rows with .done / .auto set}, oldest first."""
    qs = HabitCheck.objects.filter(user=user).select_related("item")
    if start:
        qs = qs.filter(date__gte=start)
    if end:
        qs = qs.filter(date__lte=end)
    days = defaultdict(list)
    for row in qs.order_by("date", "item__sort_order", "item_id"):
        days[row.date].append(row)
    if days:
        auto = auto_dates(user, tz, min(days), max(days))
        for day, rows in days.items():
            for row in rows:
                row.auto = day in auto.get(row.item.auto_source, ())
                row.done = row.auto or row.checked
    return dict(days)


def streaks(tiers, today):
    """
    Current and best runs from {date: tier}. An unfinished today doesn't break
    a run; it just isn't counted yet.
    """
    def runs(good):
        best = run = 0
        prev = None
        for day in sorted(d for d, t in tiers.items() if t in good):
            run  = run + 1 if prev == day - ONE_DAY else 1
            best = max(best, run)
            prev = day
        return {"current": run if prev and prev >= today - ONE_DAY else 0, "best": best}

    return {"perfect": runs({"perfect"}), "successful": runs({"perfect", "successful"})}


# ── What the pages show ──────────────────────────────────────────────────────

def can_edit(day, today):
    return today - timedelta(days=EDIT_DAYS) <= day <= today


def _row_link(row, day, today, has_plan):
    """Where to go to do (or learn how to do) an item: (url, text)."""
    if row.item.guide == "stretch":
        return reverse("day_stretch"), "How to"
    if row.item.guide == "clean":
        return reverse("day_clean"), "Tasks"
    if row.item.auto_source == HabitItem.SOURCE_JOURNAL and not row.done:
        if day != today:
            return reverse("journal_entry", args=[day.isoformat()]), "Write"
        return reverse("journal_today" if has_plan else "journal_free"), "Write"
    if row.item.auto_source == HabitItem.SOURCE_BIBLE and not row.done and has_plan:
        return reverse("schedule"), "Plan"
    return None, None


def day_summary(user, profile, day):
    """Everything the checklist card needs for one day (None if not tracked)."""
    today = profile.local_today()
    ensure_days(user, today)
    days = load_days(user, profile.tzinfo)
    if day not in days:
        return None
    rows     = days[day]
    has_plan = bool(profile.reading_plan_id and profile.plan_start_date)
    editable = can_edit(day, today)
    for row in rows:
        row.url, row.url_text = _row_link(row, day, today, has_plan)
        # The journal item only ever comes from a real entry.
        row.locked = (not editable or row.auto
                      or row.item.auto_source == HabitItem.SOURCE_JOURNAL)
    return {
        "date":     day,
        "is_today": day == today,
        "editable": editable,
        "core":     [r for r in rows if r.is_core],
        "bonus":    [r for r in rows if not r.is_core],
        "score":    score(rows),
        "streaks":  streaks({d: score(r)["tier"] for d, r in days.items()}, today),
    }


def reminder_text(summary):
    """Evening push body, or None when there's nothing left to nudge about."""
    left = [r.item.name for r in summary["core"] if not r.done]
    if not left:
        return None
    names = ", ".join(left[:3])
    if len(left) > 3:
        names += f" and {len(left) - 3} more"
    return f"You're at {summary['score']['earned']} of {summary['score']['possible']}. Left: {names}."


# ── Cleaning zones ───────────────────────────────────────────────────────────

def zone_week(day):
    """Which Monday-to-Sunday week of the month this is, 1–5, by its Monday."""
    monday = day - timedelta(days=day.weekday())
    return (monday.day - 1) // 7 + 1


def current_zone(day):
    return CleaningZone.objects.filter(week=zone_week(day)).prefetch_related("tasks").first()


HOT_SPOTS = "Two minutes on the places clutter lands: the counter, the dresser top, the entry table."

BLESSING_TASKS = [
    "Change the sheets",
    "Vacuum the main walkways",
    "Mop the kitchen and bathroom floors",
    "Dust the surfaces you can see",
    "Wipe mirrors and glass doors",
    "Empty every trash can",
    "Toss old papers and junk mail",
]

# seconds is per side when sides is 2
STRETCHES = [
    {"name": "Calf stretch", "sides": 2, "seconds": 30, "feel": "Back of the lower leg",
     "how": ["Put both hands on a wall and step one foot back.",
             "Keep the back heel down and that knee straight, then lean in.",
             "Halfway through, bend the back knee a little to reach the lower calf."]},
    {"name": "Standing quad stretch", "sides": 2, "seconds": 30, "feel": "Front of the thigh",
     "how": ["Hold a wall with one hand and your ankle with the other.",
             "Keep your knees together and stand tall.",
             "Tuck your hips under slightly instead of arching your back."]},
    {"name": "Standing hamstring stretch", "sides": 2, "seconds": 30, "feel": "Back of the thigh",
     "how": ["Rest one heel on a low step with that leg straight but not locked.",
             "Hinge forward from the hips with a flat back.",
             "Stop when you feel the pull. Don't round down to reach your toes."]},
    {"name": "Kneeling hip flexor stretch", "sides": 2, "seconds": 30, "feel": "Front of the hip on the kneeling side",
     "how": ["Kneel on one knee with the other foot flat in front. Pad the knee if it's sore.",
             "Squeeze the glute on the kneeling side and shift your hips forward.",
             "Raise the arm on the kneeling side overhead to go deeper."]},
    {"name": "Figure-4 glute stretch", "sides": 2, "seconds": 30, "feel": "Outer hip and glute",
     "how": ["Lie on your back with your knees bent.",
             "Cross one ankle over the opposite knee.",
             "Pull the bottom thigh toward your chest and keep your head down."]},
    {"name": "Cat-cow", "sides": 1, "seconds": 45, "feel": "Along the spine",
     "how": ["Start on hands and knees.",
             "Breathe out and round your back up toward the ceiling.",
             "Breathe in and let your belly drop. Take about 8 slow reps."]},
    {"name": "Doorway chest stretch", "sides": 2, "seconds": 30, "feel": "Across the chest and front of the shoulder",
     "how": ["Put one forearm on a door frame, elbow at shoulder height.",
             "Step through gently and turn your chest away from that arm.",
             "Keep the shoulder down, away from your ear."]},
    {"name": "Child's pose", "sides": 1, "seconds": 45, "feel": "Lower back and sides",
     "how": ["Kneel and sit your hips back onto your heels.",
             "Reach your arms forward and rest your forehead down.",
             "Breathe slowly into your back."]},
]
