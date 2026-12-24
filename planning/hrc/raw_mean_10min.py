"""HRC's 10-min flow and stage in the local build against their own raw readings (the gate covers the hourly datasets only).

    python raw_mean_10min.py <LOCAL_DIR>      (from envlib-ingest-hrc)

The time-weighted mean of the line through the raw readings, computed here and not with the toolkit, for every fifth interval of
every station without a silence. Then the same with the build shifted by one interval, which must disagree."""
import pathlib, sys
import numpy as np
from cfdb import open_dataset
from envlib_ingest_base import hilltop, hilltop_council as hc

c = hc.load_config('config.py'); srv = hilltop.server_key(c.BASE_URL, c.HTS); D = pathlib.Path(sys.argv[1]).expanduser(); W = 6e8
us = lambda x: x.astype('datetime64[us]').astype('int64').astype(float)
for var, meas, key, step in (('streamflow', 'Flow', 'hrc-streamflow-10min', 1e-4), ('gage_height', 'Stage', 'hrc-gage-height-10min', 1e-3)):
    n = bad = nshift = badshift = blank = 0
    with open_dataset(D / f'{key}.cfdb') as ds:
        T = us(ds['time'].values); refs = [str(r) for r in ds['station_ref'].values]
        for j, ref in enumerate(refs):
            e = np.asarray(ds[var][j].values, float).ravel(); t, v, _ = hilltop.read_record(c.CACHE_DIR, srv, meas, ref); x = us(t)
            dt = np.diff(x); g = dt > 3 * np.median(dt); ga, gb = x[:-1][g], x[1:][g]
            for i in range(0, T.size - 1, 5):
                a, b = T[i], T[i] + W
                if x[0] > a or x[-1] < b or ((ga < b) & (gb > a)).any(): continue
                xi = np.concatenate([[a], x[(x > a) & (x < b)], [b]]); m = float(np.trapezoid(np.interp(xi, x, v), xi) / W)
                if np.isfinite(e[i]): n += 1; bad += abs(m - e[i]) > step
                elif m >= 0 or var == 'gage_height': blank += 1
                if np.isfinite(e[i + 1]): nshift += 1; badshift += abs(m - e[i + 1]) > step
    print(f'{var} 10 min, {len(refs)} stations: {bad} of {n} intervals differ from their raw readings; {blank} covered intervals blank; shifted by one: {badshift} of {nshift} differ')
