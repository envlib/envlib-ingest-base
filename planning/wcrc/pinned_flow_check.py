"""The gate's criterion-5 flow stations, Inangahua Rv @ Landing (137, pinned to bubbler 2) and Karamea Rv @ Gorge WCRC
(1744, pinned to its encoder): does tethys's hourly flow equal WCRC's bubbler 1, the sensor tethys's extraction reads?
Read-only: the raw cache's `Flow (bubbler 1)` at each site, the toolkit's hourly mean (`resample`), against the gate's
tethys snapshot and the gate's envlib dump, over the gate's recent hours.

    uv run python planning/wcrc/pinned_flow_check.py GATE_DIR
"""
import glob
import json
import pathlib
import sys

import numpy as np

from envlib_ingest_base import resample

gate = pathlib.Path(sys.argv[1]).expanduser()
cache = pathlib.Path('~/data/hilltop-cache/hilltop.wcrc.govt.nz_data.hts').expanduser()
since = np.datetime64('2026-12-09T02:00', 'us')
dump = np.load(gate / 'dump-no-stage' / 'streamflow.npz', allow_pickle=True)
d_refs = [str(r) for r in dump['station_ref']]
d_t = dump['time'].astype('datetime64[us]')
stations = json.loads((gate / 'tethys' / 'flow_1h.stations.json').read_text())
for ref, name in [('137', 'flow%20%28bubbler%201%29'), ('1744', 'flow%20%28bubbler%201%29')]:
    parts = [np.load(f) for f in sorted(glob.glob(str(cache / name / ref / '*.npz')))]
    if not parts:
        print(ref, 'no bubbler 1 in the cache'); continue
    t = np.concatenate([p['t'] for p in parts]).astype('datetime64[us]')
    v = np.concatenate([p['v'] for p in parts]).astype('float64')
    bt, bv = resample(t, v, statistic='mean', freq='1h')
    b = dict(zip(bt.tolist(), bv.tolist()))
    sid = str(dump['station_id'][d_refs.index(ref)])  # tethys's ref is the site name; join by station_id, as the gate does
    assert any(s['station_id'] == sid for s in stations), (ref, sid)
    z = np.load(gate / 'tethys' / 'flow_1h' / f'{sid}.npz')
    teth = dict(zip(z['t'].astype('datetime64[us]').tolist(), z['v'].astype('float64').tolist()))
    env = dict(zip(d_t.tolist(), dump['values'][d_refs.index(ref)].astype('float64').tolist()))
    hrs = [h for h in teth if h >= since.tolist() and h in b and h in env and np.isfinite(teth[h]) and np.isfinite(b[h])
           and np.isfinite(env[h])]
    eq_b = sum(abs(teth[h] - b[h]) <= 0.00015 * max(1, abs(teth[h])) for h in hrs)
    eq_e = sum(abs(teth[h] - env[h]) <= 0.00015 * max(1, abs(teth[h])) for h in hrs)
    med = np.median([env[h] - teth[h] for h in hrs])
    print(f'{ref}: {len(hrs)} recent hours; tethys equals bubbler 1 (rel 1.5e-4) in {eq_b}, equals envlib in {eq_e}; '
          f'median envlib - tethys {med:+.3f} m3/s')
