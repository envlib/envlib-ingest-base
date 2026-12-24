"""Why HRC's hourly flow and stage differ from tethys's: every unequal hour both hold in the gate's inputs, from the raw cache.

    python gate_unequal.py <GATE_DIR>      (from envlib-ingest-hrc: reads config.py, GATE_DIR/dump and GATE_DIR/tethys)

First, is envlib right about its own readings? The time-weighted mean of the line through the raw readings is computed here, not
with the toolkit, for every hour without a silence. Then each hour that differs from tethys gets the first class that fits:
  int16 wrap         tethys is envlib minus 65.536 m (a stage above 32.767 m does not fit its packing)
  tethys averaging   tethys's own algorithm on the same raw readings gives tethys's value. tethys-utils `discrete_resample`: stamps
                     rounded to the minute, the hour marks added by interpolation, and the segments' midpoints averaged without
                     regard to their length, so it is off wherever readings are unevenly spaced
  last hour          the last hour tethys holds, which its last run saw only in part
  other              none of these: HRC changed or added readings after tethys fetched them, or a fault
"""
import collections, json, pathlib, sys
import numpy as np, pandas as pd
from envlib_ingest_base import hilltop, hilltop_council as hc

G = pathlib.Path(sys.argv[1]).expanduser(); c = hc.load_config('config.py'); srv = hilltop.server_key(c.BASE_URL, c.HTS)
H = np.timedelta64(1, 'h'); us = lambda x: x.astype('datetime64[us]').astype('int64').astype(float)


def linmean(x, v, L):
    a = us(np.array([L]))[0]; b = a + 3.6e9
    if x[0] > a or x[-1] < b: return np.nan
    xi = np.concatenate([[a], x[(x > a) & (x < b)], [b]]); yi = np.interp(xi, x, v)
    return float(np.trapezoid(yi, xi) / (b - a))


def tethys_mean(t, v):
    s = pd.Series(v, index=pd.DatetimeIndex(t).round('min')); s = s[~s.index.duplicated()]
    marks = pd.date_range(s.index[0].ceil('h'), s.index[-1].floor('h'), freq='h')
    s = s.reindex(s.index.union(marks)).interpolate('time'); mid = (s + s.shift(-1)) / 2
    return mid.resample('h').mean().dropna()


for name, prod, meas, step in (('streamflow', 'flow_1h', 'Flow', 1e-4), ('gage_height', 'stage_1h', 'Stage', 1e-3)):
    z = np.load(G / 'dump' / f'{name}.npz'); T = z['time'].astype('datetime64[us]'); cls = collections.Counter(); per = {}; own_bad = own_n = both_n = 0
    for sid, ref, nm, e in zip(z['station_id'], z['station_ref'], z['station_name'], z['values']):
        f = G / 'tethys' / prod / f'{sid}.npz'
        if not f.exists(): continue
        zz = np.load(f); tt = zz['t'].astype('datetime64[us]'); k = (tt >= T[0]) & (tt <= T[-1]); tf = np.full(T.size, np.nan)
        tf[((tt[k] - T[0]) // H).astype(int)] = zz['v'][k]; last = tt.max()
        rt, rv, _ = hilltop.read_record(c.CACHE_DIR, srv, meas, str(ref)); x = us(rt); dt = np.diff(rt); g = dt > 3 * np.median(dt); ga, gb = rt[:-1][g], rt[1:][g]
        for i in np.nonzero(np.isfinite(e))[0]:
            if ((ga < T[i] + H) & (gb > T[i])).any(): continue
            m = linmean(x, rv, T[i])
            if np.isfinite(m): own_n += 1; own_bad += abs(m - e[i]) > step
        tm = tethys_mean(rt, rv).reindex(pd.DatetimeIndex(T)).to_numpy(); both = np.isfinite(e) & np.isfinite(tf); both_n += int(both.sum()); rows = []
        for i in np.nonzero(both & (abs(e - tf) > step + 1e-9))[0]:
            if abs(tf[i] + 65.536 - e[i]) < 0.02: k_ = 'int16 wrap'
            elif abs(tm[i] - tf[i]) <= step + 1e-9: k_ = 'tethys averaging'
            elif T[i] == last: k_ = 'last hour'
            else: k_ = 'other'
            cls[k_] += 1; rows.append((k_, str(T[i])[:13], round(float(e[i]), 4), round(float(tf[i]), 4), round(float(tm[i]), 4)))
        if rows: per[f'{ref} {nm}'] = (collections.Counter(r[0] for r in rows), int(both.sum()), rows)
    print(f'== {name}: envlib against its own readings: {own_bad} of {own_n} hours differ. Unequal to tethys, of {both_n} hours both hold: {dict(cls)}')
    for s, (cc, n, rows) in sorted(per.items(), key=lambda kv: -sum(kv[1][0].values())):
        o = [r for r in rows if r[0] == 'other']
        if len(rows) > 1 or o: print(f'  {s[:44]:44} {dict(cc)} of {n}' + (f'; other (hour, envlib, tethys, tethys recomputed): {o[:2]} .. {o[-1]}' if o else ''))
