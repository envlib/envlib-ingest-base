"""WCRC's five live datasets (the commons, after create and the history backfills) against the gate's local build, over
the backfilled history (before create's first stamp, 2026-12-09T02:00). Read-only. Joins points by station_id; reports
stations on one side only and values that differ (NaN against NaN counts as equal; NaN against a value does not).

    uv run python planning/wcrc/live_vs_local.py LOCAL_DIR [FIRST_STAMP]   (from envlib-ingest-wcrc, PYTHONPATH=.)
"""
import pathlib
import sys
import tempfile

import envlib
import numpy as np
from cfdb import open_dataset

import config

local = pathlib.Path(sys.argv[1]).expanduser()
# create's first stamp: the history the backfills wrote ends there (2026-12-16's run: 2026-12-09T02:00)
end = np.datetime64(sys.argv[2] if len(sys.argv) > 2 else '2026-12-09T02:00', 'us')
cat = envlib.Catalogue()
tmp = tempfile.mkdtemp(prefix='live_vs_local-')
bad = 0
for name, cfg in config.DATASETS.items():
    meta = cfg['metadata']
    entry = next(e for e in cat.query(owner=meta['owner'], variable=meta['variable'])
                 if e.metadata.get('frequency_interval') == meta['frequency_interval'])
    var = meta['variable']
    # a fresh read cache each run: envlib's default caches by dataset id, and a dataset retracted and recreated under
    # the same id (WCRC, 2026-12-17) leaves a cache of the old remote that the new one refuses
    with entry.open(file_path=pathlib.Path(tmp) / f"{cfg['member_key']}.cfdb") as live, \
            open_dataset(local / f"{cfg['member_key']}.cfdb") as loc:
        def table(ds):
            ids = [str(s) for s in ds['station_id'].data]
            t = np.asarray(ds['time'].data).astype('datetime64[us]')
            keep = t < end
            rows = {sid: np.asarray(ds[var][i:i + 1].data, dtype='float64').reshape(-1)[keep] for i, sid in enumerate(ids)}
            return t[keep], rows
        lt, lrows = table(live)
        ot, orows = table(loc)
    common_t = np.intersect1d(lt, ot)
    li, oi = np.searchsorted(lt, common_t), np.searchsorted(ot, common_t)
    differ = 0
    for sid in set(lrows) & set(orows):
        a, b = lrows[sid][li], orows[sid][oi]
        differ += int(np.sum(~((a == b) | (np.isnan(a) & np.isnan(b)))))
    only_live, only_local = set(lrows) - set(orows), set(orows) - set(lrows)
    n_vals = sum(int(np.isfinite(r).sum()) for r in lrows.values())
    print(f'{name}: live {len(lrows)} stations, local {len(orows)}; hours {lt[0]}..{lt[-1]}; {n_vals} live values; '
          f'differ {differ}; only live {sorted(only_live)}; only local {sorted(only_local)}')
    bad += differ > 0 or bool(only_live or only_local) or n_vals == 0
print('FAIL' if bad else 'PASS')
sys.exit(1 if bad else 0)
