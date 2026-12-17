"""Were WCRC's jumped rain gauges (no stamp at 02:00-03:00 on 2026-09-27, `clock_regime.json`) still an hour off at any
time from 2026-10-17? Read-only, from the gate's dump of the local build (hourly rain by the runner's own rule): each
jumped gauge against its nearest gauge that did not jump, the sum of squared differences at lags -2..+2 h, in two-week
blocks. A gauge stamping NZDT reads an hour late, so its best lag is +1 h (it at t+1 matches the partner at t).

    python rain_lag_blocks.py GATE_DIR
"""
import json
import math
import pathlib
import sys

import numpy as np

G = pathlib.Path(sys.argv[1]).expanduser()
here = pathlib.Path(__file__).parent
reg = {r['site_id']: r['verdict'] for r in json.load(open(here / 'clock_regime.json')) if r['series'] == 'rain'}
d = np.load(G / 'dump' / 'precipitation.npz', allow_pickle=True)
refs = [str(r) for r in d['station_ref']]
t = d['time'].astype('datetime64[h]')
V = d['values'].astype(float)
geo = json.load(open(pathlib.Path('~/git/envlib-repos/ingest/envlib-ingest-wcrc/assessment/sites.geojson').expanduser()))
pos = {}
for f in geo['features']:
    p = f['properties']
    pos[str(p.get('SiteID') or p.get('site_id') or p.get('ref'))] = f['geometry']['coordinates']


def km(a, b):
    return math.hypot((a[0] - b[0]) * 111 * math.cos(math.radians(a[1])), (a[1] - b[1]) * 111)


fixed = [r for r in refs if reg.get(r) == 'fixed NZST' and r in pos]
edges = [np.datetime64('2026-10-17T00', 'h') + np.timedelta64(14 * 24 * i, 'h') for i in range(5)]
for j in [r for r in refs if reg.get(r) == 'local' and r in pos]:
    dist, f = min((km(pos[j], pos[x]), x) for x in fixed)
    a, b = V[refs.index(j)], V[refs.index(f)]
    cells = []
    for lo, hi in zip(edges, edges[1:]):
        m0 = (t >= lo) & (t < hi)
        sc = {}
        for k in range(-2, 3):
            x = a[max(0, k):len(a) + min(0, k)]
            y = b[max(0, -k):len(b) + min(0, -k)]
            tt = t[max(0, -k):len(t) + min(0, -k)]
            m = m0[max(0, -k):len(t) + min(0, -k)] & np.isfinite(x) & np.isfinite(y)
            sc[k] = float(np.sum((x[m] - y[m]) ** 2))
        wet = float(np.nansum(a[m0]))
        best = min(sc, key=sc.get)
        ratio = sc[best] / max(sc[1 if best == 0 else 0], 1e-9)
        cells.append(f'{lo.astype("datetime64[D]")}: {best:+d} h ({ratio:.2f}, {wet:.0f} mm)')
    print(f'{j} against {f} ({dist:.0f} km): ' + '; '.join(cells))
