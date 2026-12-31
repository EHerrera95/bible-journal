"""Pages and endpoints for the Perfect Day tracker."""
import calendar
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import habits
from .forms import HabitItemForm
from .models import CleaningZone, HabitCheck, HabitItem, Profile


def _profile(request):
    return Profile.objects.get_or_create(user=request.user)[0]


def _parse_day(raw, default=None):
    try:
        return date.fromisoformat(raw or "")
    except ValueError:
        return default


@login_required
def day_view(request):
    """The checklist for one day. ?date=YYYY-MM-DD, today by default."""
    profile = _profile(request)
    today   = profile.local_today()
    day     = _parse_day(request.GET.get("date"), today)
    summary = habits.day_summary(request.user, profile, day)
    if summary is None:
        return redirect("day_history")
    return render(request, "journal/day.html", {
        "day": summary,
        "prev_day": day - timedelta(days=1)
                    if HabitCheck.objects.filter(user=request.user, date=day - timedelta(days=1)).exists() else None,
        "next_day": day + timedelta(days=1) if day < today else None,
    })


@login_required
@require_POST
def day_toggle_view(request):
    """POST item=<id>, date=YYYY-MM-DD, done=1|0. Returns the day's new score."""
    profile = _profile(request)
    today   = profile.local_today()
    day     = _parse_day(request.POST.get("date"))
    habits.ensure_days(request.user, today)
    if day is None or not habits.can_edit(day, today):
        return JsonResponse({"ok": False, "error": "That day can't be changed any more."}, status=400)

    item_id = request.POST.get("item", "")
    row = (HabitCheck.objects.filter(user=request.user, date=day, item_id=item_id)
           .select_related("item").first() if item_id.isdigit() else None)
    if row is None:
        return JsonResponse({"ok": False, "error": "Item not found."}, status=404)
    if row.item.auto_source == HabitItem.SOURCE_JOURNAL:
        return JsonResponse({"ok": False, "error": "Write a journal entry to check this off."}, status=400)

    row.checked = request.POST.get("done") == "1"
    row.save(update_fields=["checked"])

    summary = habits.day_summary(request.user, profile, day)
    return JsonResponse({
        "ok": True,
        "done": {r.item_id: r.done for r in summary["core"] + summary["bonus"]},
        "score": summary["score"],
        "streaks": summary["streaks"],
    })


@login_required
def day_history_view(request):
    """Month calendar, streaks and how often each item gets done."""
    profile = _profile(request)
    today   = profile.local_today()
    habits.ensure_days(request.user, today)
    days    = habits.load_days(request.user, profile.tzinfo)
    scores  = {d: habits.score(rows) for d, rows in days.items()}

    this_month  = today.replace(day=1)
    first_month = min(days, default=today).replace(day=1)
    month = _parse_day(f"{request.GET.get('month', '')}-01", this_month)
    month = min(max(month, first_month), this_month)

    weeks = [
        [{"date": d, "score": scores.get(d), "in_month": d.month == month.month,
          "is_today": d == today} for d in week]
        for week in calendar.Calendar(firstweekday=6).monthdatescalendar(month.year, month.month)
    ]

    # Finished days only, so an unfinished today doesn't drag the rates down.
    tally = {}
    for d, rows in days.items():
        if today - timedelta(days=30) <= d < today:
            for r in rows:
                done, total, _ = tally.get(r.item_id, (0, 0, None))
                tally[r.item_id] = (done + r.done, total + 1, r.item)
    rates = [{"item": item, "done": done, "total": total, "pct": 100 * done // total}
             for done, total, item in tally.values()]
    rates.sort(key=lambda r: (not r["item"].is_core, r["pct"], r["item"].sort_order))

    return render(request, "journal/day_history.html", {
        "month": month,
        "weeks": weeks,
        "prev_month": (month - timedelta(days=1)).replace(day=1) if month > first_month else None,
        "next_month": (month + timedelta(days=31)).replace(day=1) if month < this_month else None,
        "streaks": habits.streaks({d: s["tier"] for d, s in scores.items()}, today),
        "perfect_total": sum(s["tier"] == "perfect" for s in scores.values()),
        "successful_total": sum(s["tier"] in ("perfect", "successful") for s in scores.values()),
        "days_total": len(scores),
        "rates": rates,
    })


@login_required
def day_settings_view(request):
    """Edit, add, reorder or switch off checklist items."""
    profile = _profile(request)
    today   = profile.local_today()
    habits.ensure_days(request.user, today)  # lock in earlier days before any change

    items    = list(HabitItem.objects.filter(user=request.user))
    add_form = bad_form = None

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add":
            order    = max((i.sort_order for i in items), default=0) + 1
            add_form = HabitItemForm(request.POST, prefix="new",
                                     instance=HabitItem(user=request.user, sort_order=order))
            form = add_form
        else:
            item = get_object_or_404(HabitItem, user=request.user,
                                     pk=request.POST.get("item") if request.POST.get("item", "").isdigit() else 0)
            if action in ("up", "down"):
                _move(items, item, -1 if action == "up" else 1)
                return redirect("day_settings")
            form = bad_form = HabitItemForm(request.POST, prefix=f"i{item.pk}", instance=item)

        if form.is_valid():
            saved = form.save()
            habits.sync_today(request.user, today)
            messages.success(request, f"Saved “{saved.name}”.")
            return redirect("day_settings")

    forms = [bad_form if bad_form and bad_form.instance.pk == i.pk
             else HabitItemForm(instance=i, prefix=f"i{i.pk}") for i in items]
    groups = [("Core", [f for f, i in zip(forms, items) if i.is_core]),
              ("Bonus", [f for f, i in zip(forms, items) if not i.is_core])]
    return render(request, "journal/day_settings.html", {
        "groups": groups,
        "add_form": add_form or HabitItemForm(
            prefix="new", instance=HabitItem(user=request.user)),
        "core_total": sum(i.points for i in items if i.is_core and i.active),
    })


def _move(items, item, step):
    """Swap an item with its neighbour in the same group and renumber."""
    group = [i for i in items if i.is_core == item.is_core]
    at    = group.index(item)
    to    = at + step
    if 0 <= to < len(group):
        group[at], group[to] = group[to], group[at]
    ordered = [i for i in items if i.is_core != item.is_core]
    ordered = group + ordered if item.is_core else ordered + group
    for n, i in enumerate(ordered):
        i.sort_order = n
    HabitItem.objects.bulk_update(ordered, ["sort_order"])


@login_required
def day_stretch_view(request):
    total = sum(s["sides"] * s["seconds"] for s in habits.STRETCHES)
    return render(request, "journal/day_stretch.html", {
        "stretches": habits.STRETCHES, "minutes": round(total / 60)})


@login_required
def day_clean_view(request):
    today = _profile(request).local_today()
    zone  = habits.current_zone(today)
    return render(request, "journal/day_clean.html", {
        "zone": zone,
        "week_start": today - timedelta(days=today.weekday()),
        "zones": CleaningZone.objects.prefetch_related("tasks"),
        "hot_spots": habits.HOT_SPOTS,
        "blessing": habits.BLESSING_TASKS,
    })
