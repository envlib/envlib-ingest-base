"""BOPRC's live datasets after the go-live (2026-12-25) against the gate's local build of the same day (planning/boprc-orc/orc_live_vs_local.py's method).

    uv run --project ~/git/envlib-repos/ingest/envlib-ingest-boprc python boprc_live_vs_local.py [--shift]

`history` is the hours both backfilled from one raw cache (before the local build's first stamp, 2026-12-18 02:00): every value and every missing step
should be equal. `recent` runs from there to 2026-12-25 01:00: both read the server, about 5 h apart, so a difference is a revision or late data.
--shift reads the live data one step later (the control: it must differ).
"""

import pathlib
import sys
from concurrent.futures import ThreadPoolExecutor

import cfdb
import numpy as np
from envlib import Catalogue

LOCAL = pathlib.Path('~/data/boprc-gate-2026-12-25/local').expanduser()
VAR = {'streamflow': 'streamflow', 'gage_height': 'gage-height', 'precipitation': 'precipitation'}
CUT, END, SHIFT = np.datetime64('2026-12-18T02:00'), np.datetime64('2026-12-25T01:00'), int('--shift' in sys.argv)


def by_station(ds, var):
    v = ds[var].data[:]
    v = v.T if ds[var].coord_names[0] == 'time' else v
    return ds['time'].data.astype('datetime64[m]'), dict(zip([str(s) for s in ds['station_id'].data], v.astype(float), strict=True)), dict(
        zip([str(s) for s in ds['station_id'].data], [str(s) for s in ds['station_ref'].data], strict=True))  # fmt: skip


def one(ref):
    name = f'boprc-{VAR[ref.variable]}' + ('' if ref.frequency_interval == '1h' else '-10min')
    with ref.open() as live, cfdb.open_dataset(LOCAL / f'{name}.cfdb') as loc:
        (t, a, names), (tl, b, _) = by_station(live, ref.variable), by_station(loc, ref.variable)
    out = [f'{name} {ref.dataset_id}: live {t[0]} .. {t[-1]}, {len(a)} stations, local {len(b)}; same stations: {set(a) == set(b)}']
    for label, lo, hi in (('history', max(t[0], tl[0]), CUT), ('recent', CUT, END)):
        h = t[(t >= lo) & (t < hi)]
        ia, ib = np.searchsorted(t, h) + SHIFT, np.searchsorted(tl, h)
        n, who = dict.fromkeys(('both', 'differ', 'only live', 'only local'), 0), []
        for s in sorted(set(a) & set(b)):
            x, y = a[s][ia], b[s][ib]
            fx, fy = np.isfinite(x), np.isfinite(y)
            d = fx & fy & (np.abs(x - y) > 1e-9)
            for k, m in (('both', fx & fy), ('differ', d), ('only live', fx & ~fy), ('only local', ~fx & fy)):
                n[k] += int(m.sum())
            if d.any() or (fx != fy).any():
                who.append((names[s], int(d.sum()), int((fx & ~fy).sum()), int((~fx & fy).sum())))
        out.append(f'   {label}: {h.size} steps {h[0]} .. {h[-1]}: {n}; (station, differ, only live, only local): {who[:9]}')
    return '\n'.join(out)


refs = [r for r in Catalogue().query(owner='boprc')]
print(len(refs), 'live datasets')
with ThreadPoolExecutor(3) as ex:
    print('\n'.join(ex.map(one, refs)))
