"""Take the duplicate "Red Cross Australia" off the charity pickers.

The list carried the same charity twice: "Red Cross" (redcross.org.au, chosen
by 9 organisations on 14 Dec 2026) and "Red Cross Australia" (no website,
chosen by 4). Two entries for one cause split a ballot and read as a mistake.

Hidden, not deleted or merged — the same flag 0022 used for Gamblers Help. The
four organisations that picked "Red Cross Australia" keep it, with its history;
nobody new can pick it, so the list shows one Red Cross from here on.

Matched on the whole name, case-insensitively, as 0022 does: ids differ between
the databases. Reversible: un-hides only what this hid.
"""
from django.db import migrations

DUPLICATE = "Red Cross Australia"
KEEPER = "Red Cross"


def hide(apps, schema_editor):
    Charity = apps.get_model("catalog", "Charity")
    # Only when the keeper is there to take its place; on a database without
    # it this would leave no Red Cross at all.
    if Charity.objects.filter(name__iexact=KEEPER, is_hidden=False).exists():
        Charity.objects.filter(name__iexact=DUPLICATE).update(is_hidden=True)


def unhide(apps, schema_editor):
    Charity = apps.get_model("catalog", "Charity")
    Charity.objects.filter(name__iexact=DUPLICATE).update(is_hidden=False)


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0025_competitions_for_new_sports"),
    ]

    operations = [
        migrations.RunPython(hide, unhide),
    ]
