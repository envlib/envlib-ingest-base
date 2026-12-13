#!/usr/bin/env bash
# The local build behind a council's gate (GWRC's sequence of 2026-12-09, logs in ~/data/gwrc-gate-2026-12-09/logs):
# check, create, each dataset's history backfill (--end = its first stamp at create + one interval), one update,
# all with --local, so nothing is published and nothing reports to Sentry.
#
#   planning/tdc-trc/gate_build.sh <council repo> <gate dir>
set -euo pipefail
repo=$(realpath "$1")
gate=$(realpath -m "$2")
local_dir="$gate/local"
logs="$gate/logs"
mkdir -p "$local_dir" "$logs"
cd "$repo"

uv run python ingest.py check --local "$local_dir" > "$logs/check.log" 2>&1

start=$(date +%s)
uv run python ingest.py create --local "$local_dir" > "$logs/create.log" 2>&1
echo "create: $(( $(date +%s) - start )) s" > "$logs/create.time"

: > "$logs/backfill.log"
# "<name>: first stamp <ISO>: pass it as --end ..." (runner.create)
grep -o '[a-z_0-9]*: first stamp [0-9T:.-]*' "$logs/create.log" | while read -r line; do
    name=${line%%:*}
    first=${line##* }
    step=$(uv run python -c "
import config
from envlib.vocabularies import frequency_entry
print(int(frequency_entry(config.DATASETS['$name']['metadata']['frequency_interval'])['seconds']))")
    end=$(date -u -d "${first:0:19} UTC + $step seconds" +%Y-%m-%dT%H:%M)
    echo "=== $name end $end" >> "$logs/backfill.log"
    uv run python ingest.py backfill --dataset "$name" --stations all --end "$end" --local "$local_dir" \
        >> "$logs/backfill.log" 2>&1
done

start=$(date +%s)
uv run python ingest.py update --local "$local_dir" > "$logs/update.log" 2>&1
echo "update: $(( $(date +%s) - start )) s" > "$logs/update.time"
echo "done"
