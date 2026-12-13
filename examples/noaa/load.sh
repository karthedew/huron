#!/usr/bin/env bash
# Catalog NOAA SWPC K-index collections from a fetch.py manifest. No raw files are needed.
#
#   examples/noaa/load.sh RAW_DIR
#
# RAW_DIR is fetch.py's --out directory. The
# caller logs in first (datalake login, or a token in $XDG_STATE_HOME/huron/tokens.json) as someone
# who may create catalogs in the organization: a platform admin or one of its org admins.
#
# Access: the script grants nothing. Every catalog of the organization inherits the organization's
# groups (groups.reader and the other roles of its entry in the service configuration, such as
# noaa-readers in huron.dev.yaml); when the organization has no reader group the script says so.
#
# Layout: one record per quarter in k-index.quarterly, and one record for the rolling
# three-hour product in k-index.snapshots. Re-running an unchanged manifest makes no writes.
#
# Environment: ORG (noaa), CATALOG (planetary), HURON (the command that runs the CLI; default
# `uv run --quiet --project <repo> datalake`), TREE (1; 0 skips the closing `datalake tree`).
set -euo pipefail

if [[ $# -ne 1 || ! -f "$1/manifest.json" ]]; then
  echo "usage: $0 RAW_DIR   (RAW_DIR holds fetch.py's manifest.json)" >&2
  exit 2
fi
raw="$(cd "$1" && pwd)"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
org="${ORG:-noaa}"
catalog="${CATALOG:-planetary}"
read -r -a cli_command <<<"${HURON:-uv run --quiet --project $repo datalake}"

# Identifiers are resolved against $catalog (datalake --catalog) once it exists, never against the
# caller's current catalog.
run_datalake() { "${cli_command[@]}" "$@"; }
log() { printf 'load: %s\n' "$*" >&2; }

work="$(mktemp -d "${TMPDIR:-/tmp}/noaa-load.XXXXXX")"
trap 'rm -rf "$work"' EXIT

# exists KIND ARGS...: 0 when `datalake describe KIND ARGS` finds it, 1 when not found (exit 5),
# any other failure stops the script. The JSON lands in $work/describe.json.
exists() {
  local rc=0
  run_datalake -o json describe "$@" >"$work/describe.json" 2>"$work/describe.err" || rc=$?
  case "$rc" in
    0) return 0 ;;
    5) return 1 ;;
    *) cat "$work/describe.err" >&2; exit "$rc" ;;
  esac
}

run_datalake whoami >/dev/null || { log "log in first (datalake login)"; exit 3; }

# --- catalog and access ---------------------------------------------------------------------------
if exists catalog "$catalog"; then
  python3 -I -c '
import json, sys
owner = json.load(open(sys.argv[1]))["organization"]
if owner != sys.argv[2]:
    sys.exit(f"load: the catalog belongs to {owner}, not {sys.argv[2]}")
' "$work/describe.json" "$org"
  log "catalog $catalog exists; skipped"
else
  run_datalake create catalog "$catalog" --org "$org" \
    --display-name "Planetary K-index" \
    --description "Raw NOAA SWPC Planetary K-index data: quarterly Daily Geomagnetic Data files (Fredericksburg, College and estimated planetary K and A indices) and dated snapshots of the 3-hourly planetary K-index product."
fi

# Readers come from the organization: report its organization-wide reader groups, grant nothing.
readers="$(run_datalake -o json get grants --catalog "$catalog" | python3 -I -c '
import json, sys
print(" ".join(sorted({s["group"] for s in json.load(sys.stdin)
                       if s["role"] == "reader" and s["scope"] == "organization"})))')"
if [[ -n "$readers" ]]; then
  log "$catalog is read by $org's readers: $readers"
else
  log "$org has no organization-wide reader group; set groups.reader in its service configuration entry"
fi
cli_command+=(--catalog "$catalog")

# --- namespaces -----------------------------------------------------------------------------------
# ensure_namespace PATH ALLOW: create catalog.PATH when missing, check collections_allowed otherwise.
ensure_namespace() {
  local identifier="$catalog.$1" allow="$2"
  if exists namespace "$identifier"; then
    python3 -I -c '
import json, sys
view = json.load(open(sys.argv[1]))
want = sys.argv[2] == "true"
have, identifier = view["collections_allowed"], view["identifier"]
if bool(have) != want:
    sys.exit(f"load: {identifier} has collections_allowed={have}, expected {want}")
' "$work/describe.json" "$allow"
    log "namespace $identifier exists; skipped"
  elif [[ "$allow" == true ]]; then
    run_datalake create namespace "$identifier" --allow-collections
  else
    run_datalake create namespace "$identifier"
  fi
}
ensure_namespace k-index false
ensure_namespace k-index.quarterly true
ensure_namespace k-index.snapshots true

# --- collections ----------------------------------------------------------------------------------
# The plan has one line per collection, with a namespace path and a collection name.
python3 -I - "$raw" "$work/plan.tsv" <<'PY'
import json, pathlib, sys

raw, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
manifest = json.loads((raw / "manifest.json").read_text())
lines = []
for entry in manifest:
    if entry["kind"] in ("dgd-quarter", "dgd-current-quarter"):
        year, quarter = entry["file"][:4], entry["file"][5]
        lines.append(f"k-index.quarterly\t{year}-q{quarter}")
    elif entry["kind"] == "kp-3hour-snapshot":
        lines.append("k-index.snapshots\t3-hour")
out.write_text("".join(f"{line}\n" for line in dict.fromkeys(lines)))
PY

# Describe the product, source and time coverage. Preserve metadata added by other users.
build_metadata() {
  python3 -I - "$raw" "$@" <<'PY'
import datetime as dt, json, pathlib, sys

raw = pathlib.Path(sys.argv[1])
namespace, name, existing_path, out = sys.argv[2:]
manifest = json.loads((raw / "manifest.json").read_text())
existing = json.loads(pathlib.Path(existing_path).read_text()) if existing_path != "-" else {}
before = existing.get("metadata", {})
docs = next((e["url"] for e in manifest if e["kind"] == "documentation"), None)


def instant(text, step):
    """The start of a day or 3-hour slot, or with step the end of it (exclusive), as UTC."""
    if "T" in text:
        start = dt.datetime.fromisoformat(text).replace(tzinfo=dt.timezone.utc)
        delta = dt.timedelta(hours=3)
    else:
        start = dt.datetime.combine(dt.date.fromisoformat(text), dt.time(), dt.timezone.utc)
        delta = dt.timedelta(days=1)
    return (start + delta if step else start).strftime("%Y-%m-%dT%H:%M:%SZ")


keywords = ["geomagnetic activity", "K index", "Kp", "A index", "space weather"]
source = {"publisher": "NOAA Space Weather Prediction Center (SWPC)"}
if namespace == "k-index.quarterly":
    year, quarter = name.split("-q")
    e = next(e for e in manifest if e["file"] == f"{year}Q{quarter}_DGD.txt")
    current = e["kind"] == "dgd-current-quarter"
    start, end = e["covers"]["start"], e["covers"]["end"]
    description = (
        f"Raw NOAA SWPC Daily Geomagnetic Data (DGD) file for {year} Q{quarter}, {start} to {end}:"
        " one row per UT day with the daily A index and the eight 3-hourly K indices of three sets,"
        " Fredericksburg, College and the estimated planetary index (Kp). Missing values are -1."
        " These are SWPC's preliminary values, not the definitive GFZ Kp."
    )
    if current:
        description += (
            f" This is the current quarter: SWPC reissues it daily (this copy issued {e.get('issued')})"
            " and its last day may be incomplete."
        )
    document = {
        "title": f"NOAA SWPC Daily Geomagnetic Data, {year} Q{quarter}",
        "description": description,
        "instrument": "Ground magnetometers: Fredericksburg and College observatories, SWPC planetary estimate",
        "keywords": keywords,
        "start_time": instant(start, False),
        "end_time": instant(end, True),
        "labels": {
            "source": "noaa-swpc", "product": "daily-geomagnetic-data", "quarter": name,
            "year": year, "cadence": "3-hour", "format": "text",
            "status": "in-progress" if current else "complete",
        },
    }
    source["url"] = e["url"]
else:
    entries = [e for e in manifest if e["kind"] == "kp-3hour-snapshot"]
    start = min(e["covers"]["start"] for e in entries)
    end = max(e["covers"]["end"] for e in entries)
    document = {
        "title": "NOAA SWPC planetary K-index, 3-hourly snapshots",
        "description": (
            "Dated snapshots of SWPC's noaa-planetary-k-index.json product, as fetched: about the"
            " last seven days of 3-hourly estimated planetary K index (Kp) with the running a index"
            " and the number of contributing stations, one file per retrieval date. time_tag is the"
            " start of each 3-hour interval (UT). Preliminary values, not the definitive GFZ Kp."
        ),
        "instrument": "SWPC estimated planetary K index from real-time ground magnetometers",
        "keywords": keywords,
        "start_time": instant(start, False),
        "end_time": instant(end, True),
        "labels": {
            "source": "noaa-swpc", "product": "planetary-k-index", "cadence": "3-hour",
            "format": "json", "status": "rolling",
        },
    }
    source["url"] = entries[0]["url"]
    for key, bound in (("start_time", min), ("end_time", max)):
        if key in before:
            document[key] = bound(before[key], document[key])
if docs and namespace == "k-index.quarterly":
    source["documentation"] = docs
document["source"] = source
document["labels"] = {**before.get("labels", {}), **document["labels"]}
pathlib.Path(out).write_text(json.dumps({**before, **document}, indent=2) + "\n")
PY
}

while IFS=$'\t' read -r -u 3 namespace name; do
  identifier="$catalog.$namespace.$name"
  meta="$work/$name.metadata.json"
  if exists collection "$identifier"; then
    cp "$work/describe.json" "$work/existing.json"
    build_metadata "$namespace" "$name" "$work/existing.json" "$meta"
    created=false
  else
    build_metadata "$namespace" "$name" - "$meta"
    run_datalake create collection "$identifier" --metadata "$meta"
    created=true
  fi

  # Republish the metadata when it differs (a new current-quarter issue, a new snapshot).
  if [[ "$created" == false ]]; then
    if python3 -I -c '
import json, sys
held = json.load(open(sys.argv[1]))["metadata"]
sys.exit(0 if held == json.load(open(sys.argv[2])) else 1)' "$work/existing.json" "$meta"; then
      log "$identifier: metadata unchanged"
    else
      run_datalake edit meta "$identifier" --file "$meta"
      run_datalake validate meta "$identifier"
      run_datalake publish meta "$identifier"
    fi
  fi
done 3<"$work/plan.tsv"

if [[ "${TREE:-1}" != 0 ]]; then
  run_datalake tree
fi
