"""The outside anchor (plan wcrc-clocks, step 5.1): WCRC's public dashboard, read by Mike on 2026-12-16, shows NZDT. Each
value it showed must be the reading the toolkit puts at the dashboard's time minus 13 h (true UTC), read through the
adapter (`record`, the raw cache, `SITE_CLOCKS`). `--no-table` reads every site on the server's offset, as toolkit
0.13.0 did: it must fail at Little Wanganui and Styx (the check's own failing test) and pass at Karamea and Ahaura.

    uv run python planning/wcrc-clocks/dashboard_anchor.py [--no-table]   (from envlib-ingest-wcrc, PYTHONPATH=.,
    UV_PROJECT=<envlib-ingest-base>)
"""

import sys

import numpy as np

import config
from envlib_ingest_base import hilltop_council

# (series, SiteID, site, dashboard NZDT on 2026-12-16, value in m): planning/wcrc/README.md, evidence/dashboard.md of
# review wcrc-clocks-plan-1
DASHBOARD = [
    ('stage', '840', 'Little Wanganui Rv @ SH67', '15:00:00', 1.495), ('stage', '840', '', '14:45:00', 1.499),
    ('stage', '840', '', '14:30:00', 1.499), ('stage', '840', '', '14:15:00', 1.494), ('stage', '840', '', '14:00:00', 1.513),
    ('stage', '1941', 'Styx Rv @ Bridge 1', '15:00:00', 1.012), ('stage', '1941', '', '14:45:00', 1.016),
    ('stage', '1941', '', '14:30:00', 1.024), ('stage', '1941', '', '14:15:00', 1.018), ('stage', '1941', '', '14:00:00', 1.008),
    ('stage', '2083', 'Karamea Rv @ SH67 Br', '15:00:12', 1.779), ('stage', '2083', '', '14:00:12', 1.799),
    ('stage', '1652', 'Ahaura Rv @ Gorge WCRC', '15:00:00', 2.604), ('stage', '1652', '', '14:00:00', 2.610),
]  # fmt: skip

if '--no-table' in sys.argv:
    config.SITE_CLOCKS = {}
adapter = hilltop_council.make_adapter(config)
adapter.stations('stage')
bad = []
for key, sid, _name, nzdt, value in DASHBOARD:
    true = np.datetime64(f'2026-12-16T{nzdt}', 'us') - np.timedelta64(13, 'h')
    t, v, _q = adapter.record(key, sid, start=true - np.timedelta64(1, 'm'), end=true + np.timedelta64(1, 'm'))
    got = float(v[0]) if t.size == 1 and t[0] == true else None
    ok = got is not None and abs(got - value) < 0.0005
    bad += [] if ok else [sid]
    print(f'  {"ok  " if ok else "FAIL"} {sid:>5} dashboard {nzdt} NZDT = {str(true)[11:19]} UTC: dashboard {value:.3f} m, '
          f'toolkit {"none" if got is None else f"{got:.3f} m"}')
print(f'{"PASS" if not bad else "FAIL"}: {len(DASHBOARD) - len(bad)} of {len(DASHBOARD)} dashboard values at their '
      f'dashboard time; failing sites {sorted(set(bad))}')
sys.exit(1 if bad else 0)
