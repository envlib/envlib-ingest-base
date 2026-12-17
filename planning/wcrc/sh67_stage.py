"""Read-only, two questions about WCRC's stage sites near the coast (2026-12-16).

1. Little Wanganui Rv @ SH67's latest readings as WCRC serves them, with each stamp shown three ways: as served (the
   server's NZST), in UTC by the server's offset (what envlib stores), and in NZDT (local clock time today), so they can
   be read against WCRC's public dashboard. If the dashboard shows a value an hour later than the server's stamp says,
   the logger's clock runs an hour ahead.
2. Tidal influence at Buller Rv @ SH67 Br (left out as tidal) and the kept SH67 sites: the amplitude of the M2 tide
   (12.42 h) fitted to 7 days of stage after removing a 25-h running mean, against the range of that running mean.

    uv run python planning/wcrc/sh67_stage.py   (from envlib-ingest-wcrc, PYTHONPATH=.)
"""

import numpy as np
import pandas as pd

import config
from envlib_ingest_base import hilltop_council

a = hilltop_council.make_adapter(config)
ht = a.source.ht

df = ht.get_data('Little Wanganui Rv @ SH67', 'Stage (radar)', from_date='2026-12-15 06:00', to_date='2026-12-17 00:00')
served = pd.to_datetime(df['Time'])
print('Little Wanganui Rv @ SH67, Stage (radar), mm, hourly stamps of the last 30 h:')
print('  as served (NZST)   UTC (envlib)       NZDT (clock time)   value')
for s, v in zip(served, df['Value'], strict=True):
    if s.minute == 0:
        print(f'  {s:%m-%d %H:%M}        {s - pd.Timedelta(hours=12):%m-%d %H:%M}        {s + pd.Timedelta(hours=1):%m-%d %H:%M}         {v}')
print('  last stamp served:', served.iloc[-1], 'NZST')

M2 = 12.4206012  # hours
print('\nM2 tide amplitude (mm) over 2026-12-08..15 against the 25-h running mean range (mm):')
for site in ['Buller Rv @ SH67 Br', 'Orowaiti Rv @ SH67 Br', 'Karamea Rv @ SH67 Br', 'Mokihinui Rv @ SH67 Br',
             'Little Wanganui Rv @ SH67', 'Buller Rv @ Woolfs']:  # Woolfs: inland, a control
    ml = ht.get_measurement_list(site)
    ml = ml[ml['MeasurementName'].astype(str).str.startswith('Stage')].sort_values('To', ascending=False)
    names = list(ml['MeasurementName'])  # the stage name with the newest reading first
    d = ht.get_data(site, names[0], from_date='2026-12-08 00:00', to_date='2026-12-15 00:00')
    s = pd.Series(d['Value'].astype(float).values, index=pd.to_datetime(d['Time'])).resample('15min').mean().interpolate(
        limit=4)
    trend = s.rolling('25h', center=True).mean()
    r = (s - trend).dropna()
    h = (r.index - r.index[0]).total_seconds().values / 3600
    X = np.column_stack([np.cos(2 * np.pi * h / M2), np.sin(2 * np.pi * h / M2), np.ones_like(h)])
    c, *_ = np.linalg.lstsq(X, r.values, rcond=None)
    amp = float(np.hypot(c[0], c[1]))
    explained = 1 - np.var(r.values - X @ c) / np.var(r.values)
    print(f'  {site:28s} {names[0]:18s} M2 {amp:7.0f} mm, explains {explained:5.1%} of the detrended variance; '
          f'running-mean range {trend.max() - trend.min():7.0f} mm')
