"""WCRC live (2026-12-17): are the published 15-min stage values of two corrected sites at the right time? For each
stored interval L (the trapezoid mean of the readings at L and L + 15 min, both on the grid at these sites), the
server's readings read as NZ local time (the table) must give the stored value, and read as NZST (no table) must not.
Read-only: the live commons dataset and one GetData per site.

    PYTHONPATH=. uv run python live_spot_check.py   (from envlib-ingest-wcrc)
"""
import pathlib
import tempfile

import envlib
import numpy as np
import pandas as pd

import config
from envlib_ingest_base import hilltop_council

e = next(x for x in envlib.Catalogue().query(owner='wcrc', variable='gage_height')
         if x.metadata['frequency_interval'] == '15min')
src = hilltop_council.make_adapter(config).source
with e.open(file_path=pathlib.Path(tempfile.mkdtemp()) / 'g.cfdb') as ds:
    refs = [str(r) for r in ds['station_ref'].data]
    times = np.asarray(ds['time'].data).astype('datetime64[m]')
    for sid, name in (('840', 'Little Wanganui Rv @ SH67'), ('1941', 'Styx Rv @ Bridge 1')):
        i = refs.index(sid)
        row = np.asarray(ds['gage_height'][i:i + 1].data, dtype='float64').reshape(-1)
        keep = np.isfinite(row) & (times >= np.datetime64('2026-12-17T00:00'))
        stored = dict(zip(times[keep].tolist(), row[keep].tolist()))
        d = src.ht.get_data(name, 'Stage (radar)', from_date='2026-12-17 10:00', to_date='2026-12-17 23:00')
        served = pd.Series(d['Value'].astype(float).values / 1000, index=pd.to_datetime(d['Time']))
        for label, off in (('as NZ local time (the table)', 13), ('as NZST (no table)', 12)):
            r = served.copy()
            r.index = r.index - pd.Timedelta(hours=off)
            ok = bad = 0
            for L, val in stored.items():
                a, b = pd.Timestamp(L), pd.Timestamp(L) + pd.Timedelta('15min')
                if a in r.index and b in r.index:
                    expect = (r[a] + r[b]) / 2
                    ok += abs(expect - val) <= 0.0006
                    bad += abs(expect - val) > 0.0006
            print(f'{sid} {name}: read {label}: {ok} of {ok + bad} stored intervals since 00:00 UTC match')
