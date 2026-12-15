"""ES 10-min rain: the runner's local dataset (create + backfill) against the resampler run directly on the raw cache
for the table's stations from HISTORY_START, interval by interval, up to the backfill's end."""
import pathlib, sys
import numpy as np
from cfdb import open_dataset
sys.path.insert(0, '/tmp/claude-1000/s/852928881275/scratchpad/es10/repo')
from envlib_ingest_base import hilltop, hilltop_council
from envlib_ingest_base.resample import resample
config = hilltop_council.load_config('/tmp/claude-1000/s/852928881275/scratchpad/es10/repo/config.py')
import stations as st
path = next(pathlib.Path('/tmp/claude-1000/s/852928881275/scratchpad/es10/local').rglob('*precipitation-10min*'))
END = np.datetime64('2026-12-08T02:10')
server = hilltop.server_key(config.BASE_URL, config.HTS)
with open_dataset(str(path)) as ds:
    t = ds['time'].data.astype('datetime64[m]')
    refs = ds['station_ref'].data
    keep = t < END
    stored, n_st, mismatch, n_ind, s_ind = {}, 0, 0, 0, 0.0
    vals = ds['precipitation'].data  # small: 41 stations x ~8,800 steps
    for i, ref in enumerate(refs):
        col = vals[i] if vals.shape[0] == len(refs) else vals[:, i]
        mine = {tt: float(x) for tt, x in zip(t[keep], col[keep]) if np.isfinite(x)}
        rt, rv, _q = hilltop.read_record(config.CACHE_DIR, server, 'Rainfall', str(ref))
        rsel = rt >= np.datetime64(st.HISTORY_START)
        it, iv = resample(rt[rsel], rv[rsel], statistic='sum', freq='10min', events=True, max_gap='10min')
        ind = {a: float(b) for a, b in zip(it.astype('datetime64[m]'), iv) if a < END}
        n_st += len(mine); n_ind += len(ind); s_ind += sum(ind.values())
        keys = set(mine) | set(ind)
        mismatch += sum(1 for k in keys if k not in mine or k not in ind or abs(mine[k] - ind[k]) > 0.05)
        stored[str(ref)] = sum(mine.values())
print('stations', len(refs), '| runner values before end', n_st, 'mm', round(sum(stored.values()), 1),
      '| direct resample', n_ind, 'mm', round(s_ind, 1), '| intervals differing', mismatch)
