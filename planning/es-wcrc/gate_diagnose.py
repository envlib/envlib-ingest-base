"""ES's gate failures, looked at by pattern: for hourly flow, each recent unequal hour (envlib and tethys values, the
difference) grouped by UTC hour of day, by station and by date; for rain, the "other" hours (envlib wet, tethys 0) by
the same. Reads the gate's dump and tethys snapshot (plain npz). Run with any Python that has numpy:
`python gate_diagnose.py GATE_DIR SINCE`."""
import collections
import json
import pathlib
import sys

import numpy as np

gate, since = pathlib.Path(sys.argv[1]).expanduser(), np.datetime64(sys.argv[2])


def load(name, prod, step):
    z = np.load(gate / 'dump' / f'{name}.npz')
    t = z['time'].astype('datetime64[us]')
    tst = {s['station_id']: s for s in json.loads((gate / 'tethys' / f'{prod}.stations.json').read_text())}
    out = []
    for i, sid in enumerate(z['station_id']):
        sid = str(sid)
        f = gate / 'tethys' / prod / f'{sid}.npz'
        if not f.exists():
            continue
        zz = np.load(f)
        tt, tv = zz['t'].astype('datetime64[us]'), zz['v']
        idx = {x: j for j, x in enumerate(tt)}
        for k, ti in enumerate(t):
            if ti < since or ti >= t[-1]:
                continue
            ev = z['values'][i, k]
            j = idx.get(ti)
            if j is None or np.isnan(ev) or np.isnan(tv[j]):
                continue
            if abs(ev - tv[j]) > step + 1e-9:
                out.append((str(z['station_ref'][i]), str(z['station_name'][i]), ti, float(ev), float(tv[j])))
    return out


flow = load('streamflow', 'flow_1h', 0.0001)
print('flow unequal recent hours:', len(flow))
print(' by UTC hour:', sorted(collections.Counter(int(str(r[2])[11:13]) for r in flow).items()))
print(' by date:', sorted(collections.Counter(str(r[2])[:10] for r in flow).items()))
rel = [abs(r[3] - r[4]) / max(abs(r[3]), 1e-9) for r in flow]
print(' relative difference: median %.2e, max %.2e' % (np.median(rel), max(rel)))
for r in sorted(flow, key=lambda r: -abs(r[3] - r[4]))[:8]:
    print('  ', r[0], r[1], r[2], 'envlib', round(r[3], 4), 'tethys', round(r[4], 4))
