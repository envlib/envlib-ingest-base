"""Read-only: ES 10-min rain at the 9 late-heartbeat gauges, 2026-12-15 00:00-18:00 UTC: stored intervals per hour."""
import envlib, numpy as np
LATE = ['10589', '11222', '11388', '1285', '1393', '14399', '8275', '8277', '8406']
e = [x for x in envlib.Catalogue().query(owner='es', variable='precipitation') if x.metadata.get('frequency_interval') == '10min'][0]
print('time_end', e.metadata.get('time_end'))
with e.open() as ds:
    refs = np.array([str(r) for r in ds['station_ref'].data])
    t = np.asarray(ds['time'].data).astype('datetime64[m]')
    lo = int(np.searchsorted(t, np.datetime64('2026-12-15T00:00'))); hi = int(np.searchsorted(t, np.datetime64('2026-12-15T18:00')))
    for r in LATE:
        for i in np.flatnonzero(refs == r):
            row = np.asarray(ds['precipitation'][int(i):int(i) + 1].data, dtype='float64').reshape(-1)[lo:hi]
            per_h = np.isfinite(row).reshape(-1, 6).sum(1)
            print(f'{r:>6} point {i}: stored per hour 00..17 UTC: {"".join(str(x) for x in per_h)}')
