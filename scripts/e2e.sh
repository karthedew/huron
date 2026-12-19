#!/usr/bin/env bash
# Manual pre-release check against the Docker stack (docker-compose.app.yml; Docker required).
#
# Starts the stack's backend (PostgreSQL, the migrations, Keycloak, the group directory and the
# API) as its own compose project with an empty database, logs in as the development users
# through the Keycloak realm's password grant (enabled on the development realm only), walks the
# metadata workflow without a data mount, and removes the project
# with its volume and its API image. The web and the demo seed do not start. It needs the ports of
# `make app` and `make up`, so stop those first.
#
# The API uses the organizations and grants declared in huron.dev.yaml.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
engine=docker
compose=(docker compose)
command -v docker >/dev/null 2>&1 || { engine=podman; compose=(podman compose); }
compose+=(-f docker-compose.app.yml -p huron-e2e)
# An API image of its own: huron-app-api:dev of `make app` keeps its tag and its image.
export HURON_API_IMAGE=huron-e2e-api:dev

for port in 3000 5432 8080 8081 8082; do
  if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
    echo "e2e: 127.0.0.1:$port is in use; stop make app (make app-down) or make up (make down)" >&2
    exit 1
  fi
done

# The CLI reads HURON_ISSUER as the company IdP; in dev.env it is the API's own token issuer.
unset HURON_ISSUER HURON_API_URL HURON_CLIENT_ID

./scripts/postgres-volume.sh new "${compose[@]}"
work="$(mktemp -d)"
cleanup() {
  local status=$?
  "${compose[@]}" down --remove-orphans >/dev/null || status=1
  ./scripts/postgres-volume.sh reset "${compose[@]}" >/dev/null || status=1
  if "$engine" image inspect "$HURON_API_IMAGE" >/dev/null 2>&1; then
    "$engine" image rm "$HURON_API_IMAGE" >/dev/null || status=1
  fi
  rm -rf "$work"
  exit "$status"
}
trap cleanup EXIT

export HURON_DEV_CONFIG="$root/huron.dev.yaml"

"$engine" build -f Containerfile -t "$HURON_API_IMAGE" .
"${compose[@]}" up -d --no-build --wait net api
api="http://127.0.0.1:8080"

# Only the CLI uses these directories. The container engine needs its own configuration at cleanup.
run_datalake() { XDG_CONFIG_HOME="$work/config" XDG_STATE_HOME="$work/state" uv run datalake "$@"; }
run_datalake config set api_url "$api"

# The development users' password grant and token exchange (scripts/dev-login.sh).
source "$root/scripts/dev-login.sh"
login_as() { XDG_STATE_HOME="$work/state" dev_login "$1" password "$api"; }

login_as alice
# The declared organizations exist from the start, with their org admins; none can be created.
if run_datalake create org astro; then
  echo "e2e: create org succeeded although the organizations are declared" >&2
  exit 1
fi
run_datalake get orgs
login_as bob
run_datalake create catalog heliophysics --org helio
run_datalake adm grant catalog_admin helio-catalog-admins --catalog heliophysics
login_as carol
run_datalake adm grant contributor helio-contributors --catalog heliophysics
run_datalake adm grant reader helio-readers --catalog heliophysics
run_datalake create namespace heliophysics.solar-wind --allow-collections
login_as dave
run_datalake catalog heliophysics
printf '{"title": "Run 7", "description": "End-to-end check"}\n' > "$work/meta.json"
run_datalake create collection solar-wind.run7 --metadata "$work/meta.json"
printf '{"title":"Run 7","description":"Reviewed metadata"}\n' > "$work/meta.json"
run_datalake edit meta solar-wind.run7 --file "$work/meta.json"
run_datalake validate meta solar-wind.run7
run_datalake publish meta solar-wind.run7
login_as erin
run_datalake get meta solar-wind.run7
run_datalake search -q run
run_datalake get log solar-wind.run7
login_as dave
run_datalake delete collection solar-wind.run7 --yes
echo "e2e: ok"
