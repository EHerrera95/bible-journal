"""Everything one user has logged, as plain data for backup or another app."""
from django.utils import timezone

from . import habits
from .models import HabitItem, JournalEntry, PlanDayCompletion, ReadingRecord

FORMAT_VERSION = 1


def export_data(user, profile):
    tz    = profile.tzinfo
    today = profile.local_today()
    habits.ensure_days(user, today)

    def when(moment):
        return moment.astimezone(tz).isoformat(timespec="seconds")

    days = []
    for day, rows in habits.load_days(user, tz).items():
        s = habits.score(rows)
        days.append({
            "date": day, "result": s["tier"], "finished": day < today,
            "earned": s["earned"], "possible": s["possible"], "bonus": s["bonus"],
            # done includes automatic credit, which the database doesn't store
            "items": [{"name": r.item.name, "done": r.done, "automatic": r.auto,
                       "points": r.points, "core": r.is_core} for r in rows],
        })

    entries = JournalEntry.objects.filter(user=user).select_related("plan_day__plan").order_by("entry_date")
    done    = (PlanDayCompletion.objects.filter(user=user)
               .select_related("plan_day__plan").order_by("completed_at"))
    return {
        "app": "Bible Journal",
        "format_version": FORMAT_VERSION,
        "exported_at": when(timezone.now()),
        "timezone": profile.timezone,
        "reading_plan": {
            "name": profile.reading_plan.name if profile.reading_plan else None,
            "start_date": profile.plan_start_date,
            "mode": profile.plan_mode,
        },
        "reminders": {
            "verse": profile.verse_notifications, "verse_time": profile.notify_time,
            "evening": profile.day_reminder, "evening_time": profile.day_reminder_time,
        },
        "journal_entries": [{
            "date": e.entry_date, "type": e.journal_type, "passage": e.passage_ref,
            "plan": e.plan_day.plan.name if e.plan_day else None,
            "plan_day": e.plan_day.day_number if e.plan_day else None,
            "plan_passages": e.plan_day.passages if e.plan_day else None,
            "scripture": e.scripture, "observation": e.observation,
            "application": e.application, "prayer": e.prayer,
            "created_at": when(e.created_at), "updated_at": when(e.updated_at),
        } for e in entries],
        "plan_days_completed": [{
            "plan": c.plan_day.plan.name, "day": c.plan_day.day_number,
            "passages": c.plan_day.passages, "completed_at": when(c.completed_at), "source": c.source,
        } for c in done],
        "chapters_read": list(
            ReadingRecord.objects.filter(user=user).order_by("date_read", "id")
            .values("book_id", "chapter", "start_verse", "end_verse", "date_read", "source")),
        "checklist": list(
            HabitItem.objects.filter(user=user)
            .values("name", "detail", "category", "points", "is_core", "auto_source", "active")),
        "perfect_days": days,
    }
