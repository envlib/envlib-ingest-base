"""Why ORC's gate (2026-12-21) found three flow stations unequal to tethys: EM145, EX666, EM759.

    uv run --project ~/git/envlib-repos/ingest/envlib-ingest-orc python orc_gate_flow_diagnosis.py GATE_DIR PROBE_DIR

GATE_DIR holds the gate's `dump/` and `tethys/` (`~/data/orc-gate-2026-12-21`); PROBE_DIR the probe's saved series
(`~/data/boprc-orc-probe-2026-12-21`). Two tests:

1. EM145, a revision: the probe's copy of `Discharge.Master@EM145` (fetched about 20:20 UTC on 2026-12-20) against
   today's cache at the same stamps, and the probe copy's hourly means against tethys. If ORC revised the series in
   between, the probe copy matches tethys and the cache does not.
2. EX666 and EM759, tethys's mean: tethys-utils 0.7.36 `misc.discrete_resample` (freq 'h', mean, remove_inter, closed
   'left'), copied step by step, on the cached readings. It inserts each hour's start, interpolates, averages each pair
   of neighbouring points, then averages those midpoints within the hour without weighting them by duration. If it
   reproduces tethys's stored values, the difference is tethys's unweighted mean against envlib's time-weighted one.
   EM131 (regular stamps, equal at the gate) is the control.
"""

import json
import pathlib
import sys

import numpy as np
import pandas as pd

from envlib_ingest_base import hilltop, hilltop_council

ORC = hilltop_council.load_config(pathlib.Path('~/git/envlib-repos/ingest/envlib-ingest-orc/config.py').expanduser())
SRV = hilltop_council.server_key(ORC)
G, P = (pathlib.Path(x).expanduser() for x in sys.argv[1:3])
S, E = np.datetime64('2026-12-14T03'), np.datetime64('2026-12-20T23')
st = {s['ref']: s['station_id'] for s in json.loads((G / 'tethys/flow_1h.stations.json').read_text())}
dump = np.load(G / 'dump/streamflow.npz')
refs, tE, VE = list(dump['station_ref']), dump['time'].astype('datetime64[h]'), dump['values']


def tethys(ref):
    z = np.load(G / 'tethys/flow_1h' / f'{st[ref]}.npz')
    return dict(zip(z['t'].astype('datetime64[h]'), z['v'].astype(float).ravel(), strict=True))


# 1. EM145
probe = {np.datetime64(s[:19], 's'): float(v)
         for s, v in json.loads((P / 'orc/Discharge.Master%40EM145.json').read_text()) if v != 'EMPTY'}  # fmt: skip
rt, rv, _q = hilltop.read_record(ORC.CACHE_DIR, SRV, 'Discharge.Master', 'EM145')
cache = dict(zip(rt.astype('datetime64[s]'), rv, strict=True))
both = sorted(set(probe) & set(cache))
d = np.array([cache[k] - probe[k] for k in both])
print(f'EM145: {len(both)} readings in both the probe copy and the cache; {int((np.abs(d) > 1e-6).sum())} differ')
T, hours = tethys('EM145'), {}
for k, v in probe.items():
    hours.setdefault(k.astype('datetime64[h]'), []).append(v)
cmp = np.array([np.mean(v) - T[h] for h, v in hours.items() if h in T and len(v) == 12 and S <= h < np.datetime64(
    '2026-12-20T19')])  # fmt: skip
print(f'   the probe copy\'s hourly means against tethys: {cmp.size} hours, median difference {np.median(cmp):.5f}')

# 2. EX666, EM759, and EM131 as the control
for ref in ('EX666', 'EM759', 'EM131'):
    rt, rv, _q = hilltop.read_record(ORC.CACHE_DIR, SRV, 'Discharge.Master', ref)
    df = pd.Series(rv, index=pd.DatetimeIndex(rt.astype('datetime64[ns]')))
    reg1 = pd.date_range(df.index[0].ceil('h'), df.index[-1].floor('h'), freq='h')
    s2 = pd.concat([df, pd.Series(np.nan, index=reg1[~reg1.isin(df.index)])]).sort_index()
    s3 = s2.interpolate('time')
    s4 = (s3 + s3.shift(-1)) / 2
    s5 = s4.resample('h', closed='left').agg('mean').dropna()
    s6 = s5[s5.index.isin(df.index.floor('h').unique())]
    T = tethys(ref)
    Ev = dict(zip(tE, VE[refs.index(ref)], strict=True))
    hs = [h for h in s6.index.values.astype('datetime64[h]') if h in T and h in Ev and np.isfinite(Ev[h]) and S <= h < E]
    rep = np.array([s6[pd.Timestamp(h)] for h in hs])
    tv = np.array([T[h] for h in hs])
    ev = np.array([Ev[h] for h in hs])
    print(f'{ref}: {len(hs)} hours; tethys reproduced by its own method within 1e-4 at '
          f'{int((np.abs(rep - tv) <= 1e-4).sum())} (max abs {np.abs(rep - tv).max():.5f}); envlib against tethys within '
          f'1e-4 at {int((np.abs(ev - tv) <= 1e-4).sum())} (max abs {np.abs(ev - tv).max():.5f})')  # fmt: skip
