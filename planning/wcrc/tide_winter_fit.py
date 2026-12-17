"""Verify Fable finding 1 at the tide: model fitted on winter (2026-04-06..09-26, NZST throughout if the logger follows
daylight time), then the best time shift per segment (stamps minus model). Control: a planted +60 on 06-01..06-30.
Read-only; one GetData per site."""
import sys
import numpy as np
import pandas as pd
import config
from envlib_ingest_base import hilltop_council
FREQ = [12.4206012, 12.0, 12.65834751, 23.93447213, 25.81933871, 6.210300601, 13.12727398, 11.96723606]  # M2 S2 N2 K1 O1 M4 Q1? (approx) K2
T0 = pd.Timestamp('2026-01-01')
def design(idx):
    h = (idx - T0).total_seconds().values / 3600
    return np.column_stack([np.ones_like(h)] + [f(2 * np.pi * h / p) for p in FREQ for f in (np.cos, np.sin)])
ht = hilltop_council.make_adapter(config).source.ht
SEG = ['2026-03-25', '2026-04-05 02:00', '2026-05-15', '2026-06-01', '2026-07-01', '2026-08-15', '2026-09-27 02:00', '2026-10-20',
       '2026-11-04', '2026-11-20', '2026-11-30', '2026-12-18']
for site, meas in [(sys.argv[1], sys.argv[2])]:
    d = ht.get_data(site, meas, from_date='2026-03-25 00:00', to_date='2026-12-18 00:00')
    s = pd.Series(d['Value'].astype(float).values, index=pd.to_datetime(d['Time'])).sort_index()
    s = s[~s.index.duplicated()].resample('5min').mean().interpolate(limit=6)
    r = (s - s.rolling('25h', center=True).mean()).dropna()
    for plant in (False, True):
        x = r.copy()
        if plant:
            m = (x.index >= '2026-06-01') & (x.index < '2026-06-30')
            x = pd.concat([x[~m], pd.Series(x[m].values, index=x.index[m] + pd.Timedelta('60min'))]).sort_index()
            x = x[~x.index.duplicated()]
        ref = x[(x.index >= '2026-04-06') & (x.index < '2026-09-26')]
        if plant:
            ref = ref[(ref.index < '2026-06-01') | (ref.index >= '2026-07-01')]
        coef, *_ = np.linalg.lstsq(design(ref.index), ref.values, rcond=None)
        cells = []
        for a, b in zip(SEG, SEG[1:]):
            y = x[(x.index >= a) & (x.index < b)]
            sse = {k: float(np.mean((y.values - design(y.index - pd.Timedelta(minutes=k)) @ coef) ** 2)) for k in range(-90, 91, 2)}
            k = min(sse, key=sse.get)
            cells.append(f'{a[5:10]}..{b[5:10]} {k:+d}')
        print(f'{site} {"PLANTED +60 on 06-01..06-30" if plant else "as served"}: ' + '; '.join(cells))
