"""ORC's live datasets after the history backfill (2026-12-22), against the gate's local build of 2026-12-21.

    uv run --project ~/git/envlib-repos/ingest/envlib-ingest-orc python orc_live_vs_local.py LOCAL_DIR

Both were backfilled from the same raw cache (`~/data/sos-cache`), so in the hours before the local build's create
stamp (2026-12-14 03:00) every value both hold should be equal, and the stations and missing hours should match. A
difference names a series ORC revised between the cache pulls (01:14 and 03:18 UTC on 12-21) or a defect in the live
path. Reads the whole of each dataset: ORC's are small (35-38 stations, about 9,000 steps at most).
"""

import pathlib
import sys

import cfdb
import numpy as np
from envlib import Catalogue

LOCAL = pathlib.Path(sys.argv[1]).expanduser()
FILES = {('streamflow', '1h'): 'orc-streamflow', ('precipitation', '1h'): 'orc-precipitation',
         ('streamflow', '10min'): 'orc-streamflow-10min'}  # fmt: skip
END = np.datetime64('2026-12-14T03:00')


def by_station(ds, var):
    """``(times, {station_id: values})`` with values along time, whatever the variable's dimension order."""
    t = ds['time'].data
    ids = [str(s) for s in ds['station_id'].data]
    v = ds[var].data[:]
    dims = ds[var].coord_names
    if dims[0] == 'time':
        v = v.T
    return t, dict(zip(ids, v, strict=True))


for ref in Catalogue().query(owner='orc'):
    with ref.open() as live, cfdb.open_dataset(LOCAL / f'{FILES[(ref.variable, ref.frequency_interval)]}.cfdb') as loc:
        t, a = by_station(live, ref.variable)
        tl, b = by_station(loc, ref.variable)
        print(f'{ref.variable} {ref.frequency_interval}: live {t[0]} .. {t[-1]}, {len(a)} stations; local {len(b)}; '
              f'stations only live {sorted(set(a) - set(b))}, only local {sorted(set(b) - set(a))}')
        hours = t[(t >= max(t[0], tl[0])) & (t < END)]
        ia, ib = np.searchsorted(t, hours), np.searchsorted(tl, hours)
        n = {'both': 0, 'differ': 0, 'only live': 0, 'only local': 0}
        worst = []
        for s in sorted(set(a) & set(b)):
            x, y = a[s][ia].astype(float), b[s][ib].astype(float)
            fx, fy = np.isfinite(x), np.isfinite(y)
            d = fx & fy & (np.abs(x - y) > 1e-9)
            n['both'] += int((fx & fy).sum())
            n['differ'] += int(d.sum())
            n['only live'] += int((fx & ~fy).sum())
            n['only local'] += int((~fx & fy).sum())
            if d.any() or (fx != fy).any():
                worst.append((s, int(d.sum()), int((fx != fy).sum())))
        print(f'   {hours.size} steps from {hours[0]} to before {END}: {n}; stations with any difference '
              f'(id, differ, presence): {worst[:8]}')  # fmt: skip
