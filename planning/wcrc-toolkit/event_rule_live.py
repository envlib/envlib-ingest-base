"""Step 6.2 of the 0.13.0 plan: what the event rule's new outage clause changes in the live councils' hourly rain.

For each council whose rain series logs events (ES, GWRC, MDC, TDC), every cached rain record is summed hourly at the
series' max_gap by 0.12.2's event engine and by this tree's, and every hour the first stores and the second does not
is listed with the reading that ends the silence (value, quality code, silence length). The stored values of those
hours are what the change removes from the live datasets over the cache's window (the 7-day sweep re-writes only the
last 7 days; older hours stay as stored unless backfilled).

    uv run python planning/wcrc-toolkit/event_rule_live.py OLD_RESAMPLE_PY > planning/wcrc-toolkit/event_rule_live.log

OLD_RESAMPLE_PY: 0.12.2's envlib_ingest_base/resample.py (git show 2c9c8e9:envlib_ingest_base/resample.py).
"""

import importlib.util
import pathlib
import sys

import numpy as np

from envlib_ingest_base import hilltop, hilltop_council
from envlib_ingest_base.resample import _freq_us, resample

INGEST = pathlib.Path(__file__).resolve().parents[3]
COUNCILS = ('es', 'gwrc', 'mdc', 'tdc')

spec = importlib.util.spec_from_file_location('old_resample', sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)

grand = {}
for c in COUNCILS:
    config = hilltop_council.load_config(INGEST / f'envlib-ingest-{c}' / 'config.py')
    server = hilltop.server_key(config.BASE_URL, config.HTS)
    rain = config.SERIES['rain']
    gap = rain['max_gap']
    name = hilltop_council.names_of(config, 'rain')[0]
    d = pathlib.Path(config.CACHE_DIR).expanduser() / hilltop._slug(server) / hilltop._slug(name.lower())
    sites = sorted(p.parent.name for p in d.glob('*/manifest.json'))
    n_old = n_new = 0
    rows = []
    for sid in sites:
        t, v, q = hilltop.read_record(config.CACHE_DIR, server, name, sid)
        if t.size < 2:
            continue
        to, vo = old.resample(t, v, statistic='sum', freq='1h', events=True, max_gap=gap)
        tn, _vn = resample(t, v, statistic='sum', freq='1h', events=True, max_gap=gap)
        n_old += to.size
        n_new += tn.size
        gone = sorted(set(to.tolist()) - set(tn.tolist()))
        extra = sorted(set(tn.tolist()) - set(to.tolist()))
        if extra:
            rows.append(f'  {sid}: NEW hours stored {extra[:5]}')  # must not happen: the rule only removes
        ti = t.astype('int64')
        sil = np.r_[np.inf, np.diff(ti)] / 3.6e9
        for g in gone:
            lo = np.datetime64(g, 'us')
            sel = (t > lo) & (t <= lo + np.timedelta64(1, 'h')) & (v > 0) & (sil > _freq_us(gap) / 3.6e9)
            val = dict(zip(to.tolist(), vo.tolist(), strict=True))[g]
            ends = [(str(t[i])[:19], float(v[i]), None if np.isnan(q[i]) else int(q[i]), round(float(sil[i]), 2))
                    for i in np.flatnonzero(sel)]  # fmt: skip
            rows.append(f'  {sid}: hour {str(lo)[:16]} stored {val:g} mm -> missing; ends of silence {ends}')
    grand[c] = (len(sites), n_old, n_new)
    print(f'== {c} (max_gap {gap}): {len(sites)} cached gauges, hours stored {n_old} -> {n_new} '
          f'({n_old - n_new} made missing)')
    print('\n'.join(rows) if rows else '  none')
print('totals:', grand)
