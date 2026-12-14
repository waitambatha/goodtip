#!/usr/bin/env bash
# Turn Stripe on for STAGING, in test mode only.
#
#   bash ~/projects/goodtip-staging/deploy/stripe-test-keys-staging.sh   (no sudo needed)
#
# Asks for the three Stripe TEST values (typed, not echoed), writes them into
# staging's .env (a dated backup is kept next to it), and reloads staging's
# gunicorn the way deploy.sh does (HUP to the arbiter whose cwd is staging). Refuses live keys, and refuses to touch production's checkout.
#
# In the Stripe dashboard, with "Test mode" on:
#   Developers -> API keys            : Secret key (sk_test_...) and Publishable key (pk_test_...)
#   Developers -> Webhooks -> Add     : https://staging.goodtip.com.au/stripe/webhook/
#                                       events: checkout.session.completed, invoice.paid
#                                       then reveal its Signing secret (whsec_...)
#
# To turn it off again: run with --off (blanks the three lines, restarts).
set -euo pipefail

ENV_FILE="${GOODTIP_STAGING_ENV:-/home/mbatha-goodtip/projects/goodtip-staging/.env}"
UNIT="goodtip-staging.service"

case "$ENV_FILE" in
  */goodtip-staging/.env) ;;
  *) echo "Refusing: $ENV_FILE is not staging's .env." >&2; exit 1 ;;
esac
[ -f "$ENV_FILE" ] || { echo "No such file: $ENV_FILE" >&2; exit 1; }
if grep -Eq '^DATABASE_URL=.*/goodtip_db(\?|$)' "$ENV_FILE"; then
  echo "Refusing: this .env points at the LIVE database. Fix that first." >&2; exit 1
fi

if [ "${1:-}" = "--off" ]; then
  sk=""; pk=""; wh=""
elif [ "${1:-}" = "--stdin" ]; then
  # KEY=VALUE lines piped in, e.g. from a dev machine's .env:
  #   grep '^STRIPE_' .env | ssh goodtip 'bash .../stripe-test-keys-staging.sh --stdin'
  sk=""; pk=""; wh=""
  while IFS='=' read -r name value; do
    value="${value%$'\r'}"; value="${value%\"}"; value="${value#\"}"
    case "$name" in
      STRIPE_SECRET_KEY) sk="$value" ;;
      STRIPE_PUBLISHABLE_KEY) pk="$value" ;;
      STRIPE_WEBHOOK_SECRET) wh="$value" ;;
    esac
  done
  [[ "$sk" == sk_test_* || "$sk" == rk_test_* ]] || { echo "Refusing: secret key is not a TEST key." >&2; exit 1; }
  [[ "$pk" == pk_test_* ]] || { echo "Refusing: publishable key is not a TEST key." >&2; exit 1; }
  [[ "$wh" == whsec_* ]] || { echo "Refusing: webhook secret should start whsec_." >&2; exit 1; }
else
  read -rsp "Stripe TEST secret key (sk_test_...): " sk; echo
  read -rsp "Stripe TEST publishable key (pk_test_...): " pk; echo
  read -rsp "Webhook signing secret (whsec_...): " wh; echo
  [[ "$sk" == sk_test_* || "$sk" == rk_test_* ]] || { echo "Refusing: secret key is not a TEST key." >&2; exit 1; }
  [[ "$pk" == pk_test_* ]] || { echo "Refusing: publishable key is not a TEST key." >&2; exit 1; }
  [[ "$wh" == whsec_* ]] || { echo "Refusing: webhook secret should start whsec_." >&2; exit 1; }
fi

cp -p "$ENV_FILE" "$ENV_FILE.bak-$(date +%Y%m%d-%H%M%S)"

set_line() {  # set_line NAME VALUE — replace or append, value never printed
  local name="$1" value="$2" tmp
  tmp="$(mktemp)"
  grep -v "^${name}=" "$ENV_FILE" > "$tmp" || true
  printf '%s=%s\n' "$name" "$value" >> "$tmp"
  cat "$tmp" > "$ENV_FILE"; rm -f "$tmp"
}
set_line STRIPE_SECRET_KEY "$sk"
set_line STRIPE_PUBLISHABLE_KEY "$pk"
set_line STRIPE_WEBHOOK_SECRET "$wh"
unset sk pk wh

STAGING_DIR="$(dirname "$ENV_FILE")"
want="$(readlink -f "$STAGING_DIR")"
pids=()
for pid in $(pgrep -f "gunicorn.*goodtip.wsgi" 2>/dev/null); do
  [ "$(readlink -f "/proc/$pid/cwd" 2>/dev/null)" = "$want" ] && pids+=("$pid")
done
if [ ${#pids[@]} -eq 0 ]; then
  echo "Saved, but no staging gunicorn found to reload. Run: sudo systemctl restart $UNIT" >&2; exit 1
fi
kill -HUP "${pids[@]}"
echo "Done: staging reloaded. Stripe on staging is now: $([ "${1:-}" = "--off" ] && echo off || echo TEST mode)."
