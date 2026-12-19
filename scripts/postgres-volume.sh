#!/usr/bin/env bash
# Usage: postgres-volume.sh prepare|reset|new docker compose -f FILE [-p PROJECT]
# Keep PostgreSQL 16 outside the Compose model, including on "down -v".
set -euo pipefail
case ${1:-} in
  prepare|reset|new) action=$1 ;;
  *) echo "Select prepare, reset or new." >&2; exit 2 ;;
esac
shift
engine=$1
if [[ $engine == podman-compose ]]; then engine=podman; fi

# Use the resolved name so -p, .env and COMPOSE_PROJECT_NAME all select the same volume.
volume=$("$@" config | awk '
  /^[^ ]/ {volumes = ($1 == "volumes:")}
  volumes && $1 == "name:" && $2 ~ /_postgres18-(data|demo)$/ {print $2}
')
if [[ ! $volume =~ ^([a-z0-9][a-z0-9_-]*)_postgres18-(data|demo)$ ]]; then
  echo "Cannot identify the PostgreSQL 18 volume. Check the Compose configuration." >&2
  exit 1
fi
old=${BASH_REMATCH[1]}_postgres-data
volumes=$("$engine" volume ls -q)
if grep -Fxq "$volume" <<<"$volumes"; then
  owner=$("$engine" volume inspect --format '{{index .Labels "dev.huron.postgres"}}' "$volume")
  if [[ $owner != "$volume" || $action == new ]]; then
    echo "Refusing to reuse or remove the existing volume $volume." >&2
    exit 1
  fi
  if [[ $action == reset ]]; then
    "$engine" volume rm "$volume"
  fi
  exit 0
fi

if [[ $action == reset ]]; then exit 0; fi
if grep -Fxq "$old" <<<"$volumes"; then
  if [[ $action != prepare || ${HURON_FRESH_POSTGRES:-} != 1 ]]; then
    echo "Found the PostgreSQL 16 volume $old. Startup stopped to preserve the original catalog." >&2
    echo "See README.md before choosing a fresh PostgreSQL 18 installation with HURON_FRESH_POSTGRES=1." >&2
    exit 1
  fi
  echo "Starting a separate PostgreSQL 18 database. The original data stays in $old." >&2
fi
"$engine" volume create --label "dev.huron.postgres=$volume" "$volume"
