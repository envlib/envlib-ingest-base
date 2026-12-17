"""When was each tidal WCRC logger's clock set back? Read-only (one GetData per site, 2026-09-10..now).

The tide is clockwork, so a logger stamping an hour ahead shows its tide an hour late. A tidal model (M2, S2, N2, K1,
O1, M4, fitted by least squares to the stage minus its 25-h running mean) is fitted on a reference period, then each
day is shifted against the model and the best shift (minutes, the day's stamps minus the model's time) is reported.
Expected: 0 before 2026-09-27 if the reference period is on the same clock as the days before the jump; +60 from the
jump to the set-back; 0 after it.

`--self-test` shifts the reference days of a real series by +60 min and must find +60 there.

    python tide_clock.py SITE MEASUREMENT REF_START REF_END [--self-test]   (from envlib-ingest-wcrc, PYTHONPATH=.)
"""

import sys

import numpy as np
import pandas as pd

import config
from envlib_ingest_base import hilltop_council

FREQ = {'M2': 12.4206012, 'S2': 12.0, 'N2': 12.65834751, 'K1': 23.93447213, 'O1': 25.81933871, 'M4': 6.210300601}
site, meas, ref0, ref1 = sys.argv[1:5]
SELF = '--self-test' in sys.argv
a = hilltop_council.make_adapter(config)
df = a.source.ht.get_data(site, meas, from_date='2026-09-10 00:00', to_date='2026-12-18 00:00')
s = pd.Series(df['Value'].astype(float).values, index=pd.to_datetime(df['Time'])).sort_index()
s = s[~s.index.duplicated()].resample('5min').mean().interpolate(limit=6)
r = (s - s.rolling('25h', center=True).mean()).dropna()
if SELF:  # the planted defect: the reference period's stamps an hour late
    m = (r.index >= ref0) & (r.index < ref1)
    r = pd.concat([r[~m], pd.Series(r[m].values, index=r.index[m] + pd.Timedelta('60min'))]).sort_index()
    r = r[~r.index.duplicated()]
T0 = pd.Timestamp('2026-01-01')


def design(idx):
    h = (idx - T0).total_seconds().values / 3600
    cols = [np.ones_like(h)]
    for p in FREQ.values():
        cols += [np.cos(2 * np.pi * h / p), np.sin(2 * np.pi * h / p)]
    return np.column_stack(cols)


ref = r[(r.index >= ref0) & (r.index < ref1)]
coef, *_ = np.linalg.lstsq(design(ref.index), ref.values, rcond=None)
fit = design(ref.index) @ coef
print(f'{site} {meas}: model on {ref0}..{ref1}, explains {1 - np.var(ref.values - fit) / np.var(ref.values):.1%}; '
      f'M2 amplitude {np.hypot(coef[1], coef[2]):.0f}')
shifts = range(-120, 121, 5)
for day, x in r.groupby(r.index.floor('D')):
    if x.size < 200:
        print(f'  {day:%Y-%m-%d}: {x.size} readings')
        continue
    sse = {k: float(np.mean((x.values - design(x.index - pd.Timedelta(minutes=k)) @ coef) ** 2)) for k in shifts}
    best = min(sse, key=sse.get)
    expl = 1 - sse[best] / float(np.var(x.values))
    print(f'  {day:%Y-%m-%d}: shift {best:+4d} min (fit {expl:5.1%}; at 0: {1 - sse[0] / float(np.var(x.values)):5.1%})')
