"""Keep reading plans and Bible progress in step with journal entries."""
from django.db import transaction

from .models import JournalEntry, PlanDayCompletion, ReadingRecord
from .passages import chapters_in


def entry_chapters(entry):
    """Chapters an entry covers: its plan day's reading plus its own passage."""
    chapters = chapters_in(entry.plan_day.passages, whole_books=True) if entry.plan_day else []
    return chapters + [c for c in chapters_in(entry.passage_ref) if c not in chapters]


def record_chapters(entry):
    """Mark an entry's chapters read. Returns how many were new."""
    created = 0
    for book_id, chapter in entry_chapters(entry):
        whole = ReadingRecord.objects.filter(
            user=entry.user, book_id=book_id, chapter=chapter, start_verse=None, end_verse=None)
        if not whole.exists():
            ReadingRecord.objects.create(
                user=entry.user, book_id=book_id, chapter=chapter, date_read=entry.entry_date,
                source=ReadingRecord.SOURCE_JOURNAL, journal_entry=entry)
            created += 1
    return created


@transaction.atomic
def delete_entry(entry):
    """
    Delete an entry along with the progress that came from it. Anything marked
    by hand stays, and so does anything another entry also covers.
    """
    user   = entry.user
    others = JournalEntry.objects.filter(user=user).exclude(pk=entry.pk).select_related("plan_day")

    for done in PlanDayCompletion.objects.filter(
            journal_entry=entry, source=PlanDayCompletion.SOURCE_JOURNAL):
        other = others.filter(plan_day_id=done.plan_day_id).order_by("entry_date").first()
        if other:
            done.journal_entry = other
            done.save(update_fields=["journal_entry"])
        else:
            done.delete()

    records = ReadingRecord.objects.filter(
        journal_entry=entry, source=ReadingRecord.SOURCE_JOURNAL)
    lost = set(records.values_list("book_id", "chapter"))
    records.delete()
    entry.delete()
    if lost:
        for other in others.order_by("entry_date"):
            if lost.intersection(entry_chapters(other)):
                record_chapters(other)
