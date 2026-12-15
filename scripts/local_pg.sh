#!/usr/bin/env bash
# Start the local dev Postgres without Docker.
#
# The dev database used to be a docker container (goodtip_db, port 5434). On a
# machine without Docker this runs a plain Postgres cluster in the user's home
# on the same port, with the same database name and user, so .env's
# DATABASE_URL / LOCAL_DATABASE_URL work unchanged. Local connections only,
# trust auth: it listens on 127.0.0.1 and nothing else.
#
#   ./scripts/local_pg.sh          # start it (creates it the first time)
#   ./scripts/local_pg.sh stop
set -euo pipefail
DATA="${GOODTIP_PGDATA:-$HOME/.local/share/goodtip-postgres}"
PORT=5434

if [ "${1:-}" = stop ]; then
  pg_ctl -D "$DATA" stop -m fast
  exit 0
fi
if pg_isready -q -h 127.0.0.1 -p $PORT; then
  echo "local Postgres already running on $PORT"
  exit 0
fi
if [ ! -d "$DATA" ]; then
  mkdir -p "$(dirname "$DATA")"
  initdb -D "$DATA" -U mbatha --auth=trust >/dev/null
fi
pg_ctl -D "$DATA" -o "-p $PORT -k '' -c listen_addresses=127.0.0.1" -l "$DATA/server.log" start >/dev/null
for _ in $(seq 1 30); do pg_isready -q -h 127.0.0.1 -p $PORT && break; sleep 0.5; done
createdb -h 127.0.0.1 -p $PORT -U mbatha goodtip 2>/dev/null || true
echo "local Postgres running on 127.0.0.1:$PORT (data in $DATA)"
