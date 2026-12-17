"""When was a jumped WCRC logger set back to NZST? Read-only, from the raw cache: the lag that best matches a pair of
gauges on one river, week by week, where one gauge's clock never changed (no jump on 2026-09-27, `clock_regime.json`).
A logger stamping NZDT reads an hour late against its partner, so its best lag moves by 60 min on the week it was
reset.

The match is on first differences of the 5-min stage series (each resampled to 5 min by the reading at or before),
lags -180..+180 min in 5-min steps, scored by the sum of squared differences of the standardised differences.

    uv run python planning/wcrc/reset_lag.py [FIXED_ID:JUMPED_ID ...]   (from envlib-ingest-wcrc, PYTHONPATH=.)
"""

import sys

import numpy as np
import pandas as pd

import config
import stations
from envlib_ingest_base import hilltop

SRV = 'hilltop.wcrc.govt.nz_data.hts'
PAIRS = [a.split(':') for a in sys.argv[1:]] or [['139', '1642'], ['1716', '1717']]


def series(sid):
    name = stations.MEASUREMENTS['stage'][sid]['name']
    t, v, _q = hilltop.read_record(config.CACHE_DIR, SRV, name, sid)
    s = pd.Series(v, index=pd.DatetimeIndex(t.astype('datetime64[us]'))).sort_index()
    return s[~s.index.duplicated()].resample('5min').last().ffill(limit=2)


for fixed, jumped in PAIRS:
    a, b = series(fixed).diff(), series(jumped).diff()
    print(f'stage {fixed} (fixed) against {jumped} (jumped); best lag in minutes, {jumped} behind {fixed} when positive:')
    for wk, chunk in a.groupby(a.index.to_period('W-SUN')):
        x = chunk
        best = None
        for lag in range(-180, 181, 5):
            y = b.shift(-lag // 5).reindex(x.index)
            m = x.notna() & y.notna()
            if m.sum() < 500 or x[m].std() == 0 or y[m].std() == 0:
                continue
            xs, ys = (x[m] - x[m].mean()) / x[m].std(), (y[m] - y[m].mean()) / y[m].std()
            score = float(((xs - ys) ** 2).mean())
            if best is None or score < best[1]:
                best = (lag, score)
        amp = float(x.abs().sum())
        print(f'  week {wk.start_time:%m-%d}: ' + (f'lag {best[0]:+4d} min (score {best[1]:.3f}), activity {amp:.0f} mm'
                                                    if best else 'not enough readings'))
