#!/usr/bin/env bash
# ECan's two 15-min datasets: create them on the envlib commons, then backfill their history from the raw cache (~/data/ecan-cache).
# PUBLISHES. Run it with the ECan cron paused. Safe to run again: `create` skips a dataset that exists, and a backfill stores only what is missing.
#   bash go_live.sh check    ids, sites and credentials; publishes nothing (one test object is written and deleted per dataset)
#   bash go_live.sh          refresh the cache (about 5 min), create, both backfills, then one ordinary update; stops at the first failure
# The refresh is not optional: `create` holds the last 7 days, so an older cache leaves a hole between the two (review ecan-feed-code-1, finding 2).
set -euo pipefail
G="$HOME/data/ecan-feed-2026-12-24"; LOG="$G/create-live.log"
cd "$HOME/git/envlib-repos/ingest/envlib-ingest-ecan-env"
unset ENVLIB_COMMONS_TOML ENVLIB_MEMBER_TOML
export PYTHONPATH=.:raw
if [ "${1:-}" = check ]; then exec uv run --no-sync python -u raw/ingest.py check; fi
uv run --no-sync python -u raw/assess.py cache --refresh --series flow stage
uv run --no-sync python - <<'E'
import sys, numpy as np, config
from envlib_ingest_base import hilltop
age = {}
for key in ('flow', 'stage'):
    root = hilltop.site_dir(config.CACHE_DIR, config.CACHE_SERVER, key, 'x').parent
    newest = [np.load(p)['t'][-1] for p in root.glob('*/readings.npz') if np.load(p)['t'].size]
    age[key] = float((np.datetime64('now', 'us') - np.array(newest).astype('datetime64[us]').max()) / np.timedelta64(1, 'h'))
    old = sum(np.datetime64('now', 'us') - np.array(newest).astype('datetime64[us]') > np.timedelta64(3, 'D'))
    print(f'cache {key}: {len(newest)} sites, newest reading {age[key]:.1f} h ago, {old} sites over 3 days old')
    if age[key] > 24 or old > 10:
        sys.exit(f'STOP: the {key} cache is old; the backfill would leave a hole')
E
uv run --no-sync python -u raw/ingest.py create 2>&1 | tee -a "$LOG"
for d in streamflow_15min gage_height_15min; do
  END=$(sed -nE "s/.* INFO $d: first stamp ([0-9T:-]+): pass it.*/\1/p" "$LOG" | tail -1)
  if [ -z "$END" ]; then echo "STOP: create logged no first stamp for $d; it was not backfilled"; exit 1; fi
  echo "== backfill $d, to $END"
  uv run --no-sync python -u raw/ingest.py backfill --dataset "$d" --stations all --end "$END" --lease 1800 2>&1 | tee -a "$G/backfill-live.log"
done
echo "== one update of all five datasets, as the cron runs it"
uv run --no-sync python -u raw/ingest.py update 2>&1 | tee -a "$G/update-live.log"
echo "ALL DONE"
