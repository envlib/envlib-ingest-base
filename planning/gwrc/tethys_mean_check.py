"""Does tethys-utils' discrete_resample (tethys's hourly mean for flow and stage) reproduce tethys's stored values at the
stations the gate flagged? Raw readings from the dump's source cache, the tethys snapshot, the envlib dump."""
import json, sys
import numpy as np, pandas as pd
G = '/home/mike/data/gwrc-gate-2026-12-09'
from envlib_ingest_base import hilltop
SRV = 'hilltop.gw.govt.nz_data.hts'

def tethys_rule(t, v):  # tethys_utils.misc.discrete_resample(s, '1H', 'mean', True, closed='left'), restated
    s = pd.Series(v, index=pd.DatetimeIndex(t))
    reg1 = pd.date_range(s.index[0].ceil('h'), s.index[-1].floor('h'), freq='h')
    s2 = pd.concat([s, pd.Series(np.nan, index=reg1[~reg1.isin(s.index)])]).sort_index()
    s3 = s2.interpolate('time')
    s4 = (s3 + s3.shift(-1)) / 2
    s5 = s4.resample('h', closed='left').agg('mean').dropna()
    return s5[s5.index.isin(s.index.floor('h').unique())]

for name, meas, prod, sid_ref, f in (('gage_height', 'Stage', 'stage_1h', '11452', 0.001), ('gage_height', 'Stage', 'stage_1h', '14275', 0.001),
                                   ('gage_height', 'Stage', 'stage_1h', '6954', 0.001), ('streamflow', 'Flow', 'flow_1h', '2630', 1.0)):
    z = np.load(f'{G}/dump/{name}.npz'); i = list(z['station_ref']).index(sid_ref); sid = str(z['station_id'][i])
    tz = np.load(f'{G}/tethys/{prod}/{sid}.npz'); tt, tv = tz['t'].astype('datetime64[us]'), tz['v']
    rt, rv, rq = hilltop.read_record('~/data/hilltop-cache', SRV, meas, sid_ref)
    rec = rt >= np.datetime64('2026-12-02T03:00')
    secs = np.unique((rt[rec].astype('datetime64[s]').astype('int64') % 900))
    tr = tethys_rule(rt[rec], rv[rec])
    e = pd.Series(z['values'][i], index=pd.DatetimeIndex(z['time']))
    ts = pd.Series(tv, index=pd.DatetimeIndex(tt))
    common = tr.index.intersection(ts.index).intersection(e.dropna().index)
    common = common[common < pd.Timestamp('2026-12-09T02:00')]
    d_rule = np.abs(tr[common] - ts[common]); d_env = np.abs(e[common] - ts[common])
    tol = 0.001 if f == 0.001 else 0.0001
    print(f'{sid_ref} {name}: stamps mod 15 min (s) {secs[:6]}; hours {len(common)}; tethys vs its own rule: '
          f'{int((d_rule > tol + 1e-9).sum())} differ (max {d_rule.max():.4f}); tethys vs envlib: {int((d_env > tol + 1e-9).sum())} differ '
          f'(median {np.median(ts[common] - e[common]):.4f}, max {d_env.max():.4f})')
