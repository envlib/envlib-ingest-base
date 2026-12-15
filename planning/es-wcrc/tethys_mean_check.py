"""Does tethys's own hourly mean (tethys_utils.misc.discrete_resample, restated as in GWRC's planning/gwrc/
tethys_mean_check.py) reproduce tethys's stored ES flow at the stations the gate flagged? Raw readings from the raw
cache, the gate's tethys snapshot and envlib dump; recent hours from SINCE, the build's newest left out. For each
station: hours compared, how many tethys values differ from tethys's own rule and from envlib by more than one step.
    uv run python tethys_mean_check.py GATE_DIR SINCE REF [REF ...]   (from envlib-ingest-es)"""
import pathlib
import sys

import numpy as np
import pandas as pd

from envlib_ingest_base import hilltop

G = pathlib.Path(sys.argv[1]).expanduser()
SINCE = pd.Timestamp(sys.argv[2])
SRV = 'odp.es.govt.nz_data.hts'
STEP = 0.0001


def tethys_rule(t, v):  # tethys_utils.misc.discrete_resample(s, '1H', 'mean', True, closed='left'), restated
    s = pd.Series(v, index=pd.DatetimeIndex(t))
    reg1 = pd.date_range(s.index[0].ceil('h'), s.index[-1].floor('h'), freq='h')
    s2 = pd.concat([s, pd.Series(np.nan, index=reg1[~reg1.isin(s.index)])]).sort_index()
    s3 = s2.interpolate('time')
    s4 = (s3 + s3.shift(-1)) / 2
    s5 = s4.resample('h', closed='left').agg('mean').dropna()
    return s5[s5.index.isin(s.index.floor('h').unique())]


z = np.load(G / 'dump' / 'streamflow.npz')
refs = [str(r) for r in z['station_ref']]
last = pd.Timestamp(z['time'].astype('datetime64[us]')[-1])
for ref in sys.argv[3:]:
    i = refs.index(ref)
    sid = str(z['station_id'][i])
    tz = np.load(G / 'tethys' / 'flow_1h' / f'{sid}.npz')
    ts = pd.Series(tz['v'], index=pd.DatetimeIndex(tz['t'].astype('datetime64[us]')))
    rt, rv, _rq = hilltop.read_record('~/data/hilltop-cache', SRV, 'Flow', ref)
    keep = rt >= np.datetime64(SINCE - pd.Timedelta('1D'))
    tr = tethys_rule(rt[keep], rv[keep])
    e = pd.Series(z['values'][i], index=pd.DatetimeIndex(z['time'].astype('datetime64[us]')))
    common = tr.index.intersection(ts.index).intersection(e.dropna().index)
    common = common[(common >= SINCE) & (common < last)]
    d_rule = np.abs(tr[common] - ts[common])
    d_env = np.abs(e[common] - ts[common])
    print(f'{ref} {z["station_name"][i]}: hours {len(common)}; tethys vs its own rule: {int((d_rule > STEP + 1e-9).sum())} '
          f'differ (max {d_rule.max():.4f}); tethys vs envlib: {int((d_env > STEP + 1e-9).sum())} differ (max {d_env.max():.4f})')
