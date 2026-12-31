from django.db import migrations

ZONES = [
    (1, "Entry, front porch and dining room", [
        "Sweep the porch and shake out the mats",
        "Clear and wipe the dining table and chairs",
        "Put away shoes, bags and coats by the door",
        "Wipe the front door, handles and light switches",
        "Dust the baseboards and light fixtures",
        "Vacuum or mop under the table",
    ]),
    (2, "Kitchen", [
        "Clear old food from the fridge and wipe one shelf",
        "Clean the microwave inside and out",
        "Wipe cabinet fronts and handles",
        "Scrub the stovetop and the counter behind it",
        "Tidy one drawer or one pantry shelf",
        "Clean the high chair and the trash can",
    ]),
    (3, "Main bathroom and kids' rooms", [
        "Scrub the tub or shower",
        "Clean the toilet, base included",
        "Wipe the counter, sink and mirror",
        "Clear out empty bottles and old medicine",
        "Sort outgrown clothes into a donate bag",
        "Return toys to their bins and wipe the changing area",
    ]),
    (4, "Master bedroom and closet", [
        "Clear the nightstands and dresser top",
        "Vacuum under and around the bed",
        "Pull five things from the closet to donate",
        "Straighten one shelf or drawer",
        "Dust the fan, blinds and headboard",
        "Put away the laundry pile",
    ]),
    (5, "Living room and garage", [
        "Vacuum the couch and under the cushions",
        "Dust the TV, shelves and fan",
        "Cut the toy pile down to what fits the bins",
        "Wipe remotes, switches and door handles",
        "Clear one corner of the garage",
        "Break down boxes and take out the recycling",
    ]),
]


def seed(apps, schema_editor):
    Zone = apps.get_model("journal", "CleaningZone")
    Task = apps.get_model("journal", "ZoneTask")
    for week, name, tasks in ZONES:
        zone = Zone.objects.create(week=week, name=name)
        Task.objects.bulk_create(
            [Task(zone=zone, text=text, sort_order=i) for i, text in enumerate(tasks)])


class Migration(migrations.Migration):
    dependencies = [("journal", "0007_perfect_day")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
