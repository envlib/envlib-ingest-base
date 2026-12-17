"""Read-only: a series' stamps from 2026-09-20 to now, with every change of phase (seconds into its step) and every
gap of 45 min or more, to find when a logger's clock was set (a jump forward leaves a gap; a reset back to NZST moves
the phase or leaves a short overlap the server overwrites).

    uv run python planning/wcrc/clock_history.py SERIES SITE_ID   (from envlib-ingest-wcrc, PYTHONPATH=.)
"""
import sys

import numpy as np
import pandas as pd

import config
from envlib_ingest_base import hilltop_council

key, sid = sys.argv[1], sys.argv[2]
a = hilltop_council.make_adapter(config)
a.stations(key)
name, meas = a._rows[key][sid]['SiteName'], a._name_of(key, sid)
df = a.source.ht.get_data(name, meas, from_date='2026-09-20 00:00', to_date='2026-12-18 00:00')
t = pd.to_datetime(df['Time']).reset_index(drop=True)
d = t.diff().dt.total_seconds() / 60
step = float(d.median())
phase = (t - t.dt.floor(f'{int(step)}min')).dt.total_seconds().round().astype(int)
print(f'{key} {sid} {name} {meas}: {t.size} readings {t.iloc[0]} .. {t.iloc[-1]}, step {step:g} min')
print('phase changes (server stamp: old s -> new s):')
ch = phase.ne(phase.shift()) & phase.shift().notna()
for i in np.flatnonzero(ch.values)[:30]:
    print(f'  {t[i]}  {phase[i - 1]} -> {phase[i]}  (spacing {d[i]:g} min)')
big = [(f'{t[i - 1]:%m-%d %H:%M}', f'{d[i]:g}') for i in np.flatnonzero((d >= 45).values)]
print(f'gaps of 45 min or more ({len(big)}): first', big[:4], 'last', big[-6:])
print('gaps of 60-80 min (a forward jump at 15 min or less):', [(f'{t[i - 1]:%m-%d %H:%M}', f'{d[i]:g}') for i in np.flatnonzero(((d >= 60) & (d <= 80)).values)])
print('spacings below the step:', [(f'{t[i]:%m-%d %H:%M:%S}', f'{d[i]:g}') for i in np.flatnonzero((d < step - 0.5).values)][:30])
