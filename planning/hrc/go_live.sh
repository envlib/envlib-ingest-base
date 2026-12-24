#!/usr/bin/env bash
# HRC's go-live: create the five datasets on the envlib commons, then backfill each one's history from the raw cache.
# PUBLISHES. Safe to run again: `create` skips a dataset that exists, and a backfill stores only what is missing.
#   bash go_live.sh          create, then the five backfills; stops at the first failure
#   bash go_live.sh show     only print what the backfills would run, from the log of an earlier create
set -euo pipefail
G="$HOME/data/hrc-gate-2026-12-24"; LOG="$G/create-live.log"
cd "$HOME/git/envlib-repos/ingest/envlib-ingest-hrc"
unset ENVLIB_HILLTOP_VIA ENVLIB_COMMONS_TOML ENVLIB_MEMBER_TOML
if [ "${1:-}" != show ]; then uv run --no-sync python -u ingest.py create 2>&1 | tee -a "$LOG"; fi
declare -A END
for d in streamflow gage_height precipitation streamflow_10min gage_height_10min; do
  END[$d]=$(sed -nE "s/.* INFO $d: first stamp ([0-9T:-]+): pass it.*/\1/p" "$LOG" | head -1)
  if [ -z "${END[$d]}" ]; then echo "STOP: create logged no first stamp for $d; no backfill was run"; exit 1; fi
done
for d in streamflow gage_height precipitation streamflow_10min gage_height_10min; do
  echo "== backfill $d, to ${END[$d]}"
  if [ "${1:-}" = show ]; then continue; fi
  uv run --no-sync python -u ingest.py backfill --dataset "$d" --stations all --end "${END[$d]}" --lease 1800 2>&1 | tee -a "$G/backfill-live.log"
done
echo "ALL DONE"
