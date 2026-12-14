#!/usr/bin/env bash
# Copy live's uploaded files (profile photos, org logos, wall pictures) into
# staging, so the pictures staging's copied database names actually exist.
#
#   bash ~/projects/goodtip-staging/deploy/copy-live-media-to-staging.sh
#
# One way only: live is read, never written. Nothing on staging is overwritten
# or deleted (--update=none), so a picture uploaded on staging during testing stays.
set -euo pipefail
LIVE="/home/mbatha-goodtip/projects/goodtip/media"
STAGING="/home/mbatha-goodtip/projects/goodtip-staging/media"
[ -d "$LIVE" ] || { echo "No live media folder at $LIVE" >&2; exit 1; }
mkdir -p "$STAGING"
before=$(find "$STAGING" -type f | wc -l)
cp -r --update=none "$LIVE/." "$STAGING/"
after=$(find "$STAGING" -type f | wc -l)
echo "Copied $((after - before)) new file(s) from live into staging ($after in staging now)."
