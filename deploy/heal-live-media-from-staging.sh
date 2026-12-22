#!/usr/bin/env bash
# Put back pictures LIVE names but no longer has, from STAGING's copy.
# (Ian, 22 Dec 2026: his author photo and the Harry Grant share card were
# broken on goodtip.com.au — the files had gone from live's media folder,
# and a missing /media/ address falls through to the coming-soon redirect.)
#
#   bash ~/projects/goodtip-staging/deploy/heal-live-media-from-staging.sh           # look only
#   bash ~/projects/goodtip-staging/deploy/heal-live-media-from-staging.sh --apply   # do it
#
# Two things, both only where live's file is MISSING:
#  1. Every uploaded file a live row names (news pictures, share cards, logos,
#     photos...) that staging has at the same path is copied across.
#  2. A profile photo live has lost, where the same person (same email) has a
#     working photo on staging, is copied across and live's row is pointed at it.
# Nothing on live is overwritten or deleted. Staging is only read.
set -euo pipefail
HOME_DIR="/home/mbatha-goodtip/projects"
LIVE="$HOME_DIR/goodtip"
STAGING="$HOME_DIR/goodtip-staging"
APPLY=0; [ "${1:-}" = "--apply" ] && APPLY=1
STAGING_URL=$(grep -E '^DATABASE_URL=' "$STAGING/.env" | head -1 | cut -d= -f2- | tr -d '"'"'")
[ -n "$STAGING_URL" ] || { echo "No DATABASE_URL in $STAGING/.env" >&2; exit 1; }
case "$STAGING_URL" in */goodtip_db|*/goodtip_db\?*) echo "Staging's .env names goodtip_db — stopping." >&2; exit 1;; esac

cd "$LIVE"
APPLY=$APPLY STAGING_URL="$STAGING_URL" LIVE_MEDIA="$LIVE/media" STAGING_MEDIA="$STAGING/media" \
  venv/bin/python manage.py shell <<'PY'
import os, shutil
from pathlib import Path
import dj_database_url
from django.apps import apps
from django.db import connection, connections, models

apply = os.environ["APPLY"] == "1"
live, stg = Path(os.environ["LIVE_MEDIA"]), Path(os.environ["STAGING_MEDIA"])
assert connection.settings_dict["NAME"] == "goodtip_db", "run this from LIVE's checkout"

def copy(name):
    dest = live / name
    if apply:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(stg / name, dest)

# 1. files live names, staging has
fixed = 0
for model in apps.get_models():
    fields = [f.name for f in model._meta.get_fields() if isinstance(f, models.FileField)]
    for field in fields:
        try:
            names = list(model.objects.exclude(**{field: ""}).exclude(**{f"{field}__isnull": True}).values_list(field, flat=True).distinct())
        except Exception as e:  # a table this database does not have yet
            print(f"skipped {model._meta.label}.{field}: {type(e).__name__}")
            continue
        for name in names:
            if name and not (live / name).exists() and (stg / name).exists():
                print(("copied  " if apply else "would copy  ") + name)
                copy(name); fixed += 1

# 2. lost profile photos, from the same person's staging photo
cfg = dj_database_url.parse(os.environ["STAGING_URL"], conn_max_age=0)
for k, v in dict(ATOMIC_REQUESTS=False, AUTOCOMMIT=True, CONN_HEALTH_CHECKS=False, TIME_ZONE=None, OPTIONS={}, TEST={}).items():
    cfg.setdefault(k, v)
connections.databases["staging_ro"] = cfg
assert connections["staging_ro"].settings_dict["NAME"] != "goodtip_db"
User = apps.get_model("accounts", "User")
for u in User.objects.exclude(avatar="").only("id", "email", "avatar"):
    if (live / u.avatar.name).exists():
        continue
    s = User.objects.using("staging_ro").only("id", "avatar").filter(email=u.email).first()
    if not s or not s.avatar or not (stg / s.avatar.name).exists():
        print(f"no staging photo to use for user {u.pk} ({u.avatar.name} is missing)")
        continue
    print(("fixed   " if apply else "would fix  ") + f"user {u.pk}: {u.avatar.name} -> {s.avatar.name}")
    if not (live / s.avatar.name).exists():
        copy(s.avatar.name)
    if apply:
        User.objects.filter(pk=u.pk).update(avatar=s.avatar.name)
    fixed += 1
connections["staging_ro"].close()
print(("Done: " if apply else "Look-only run: ") + f"{fixed} change(s)" + ("" if apply else " — add --apply to make them."))
PY
