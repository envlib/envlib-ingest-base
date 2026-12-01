"""Stored ECan rain (each ref's live point) vs ECan's 1_Month feed through production fetch_and_resample. Read-only.
Usage: .venv/bin/python planning/ecan_rain_month_compare.py <out.npz>   (saves the diffs for a before/after comparison)

Each ref's LIVE point is used: a coordinate change leaves a dead point with the same station_ref. ECan fills in
recent hours as telemetry arrives, so differences in the newest hour or two are expected. Used for the 2026-11-30
rain re-fetch (planning/hilltop-migration.md, "Rain re-fetch")."""
import collections, datetime as dt, pathlib, sys
import numpy as np, envlib
E = pathlib.Path.home() / 'git/envlib-repos/ingest/envlib-ingest-ecan-env'
sys.path[:0] = [str(E / 'raw'), str(E)]
import config, source
now = np.datetime64(dt.datetime.now(dt.timezone.utc).replace(tzinfo=None), 'us')
print('now UTC', now)
cfg = config.DATASETS['precipitation']
stations = source.discover_stations(cfg)
fresh = source.fetch_and_resample(cfg, '1_Month', stations)
r = envlib.Catalogue().query(owner='ecan', variable='precipitation')[0]
ds = r.open()
t = ds['time'].data.astype('datetime64[us]'); refs = [str(x) for x in ds['station_ref'].data]
first = min(ft[0] for ft, _ in fresh.values()).astype('datetime64[us]')
i0 = int(np.searchsorted(t, first))
vals = ds['precipitation'][:, i0:].data; st = t[i0:]
ds.close()
print('fresh sites', len(fresh), 'first fresh hour', first, '| stored last step', st[-1])
live = {}
for j, ref in enumerate(refs):
    nn = np.nonzero(~np.isnan(vals[j]))[0]; k = nn[-1] if nn.size else -1
    if ref not in live or k > live[ref][1]: live[ref] = (j, k)
rows = []
for ref, (ft, fv) in fresh.items():
    if ref not in live: print('not stored:', ref); continue
    j = live[ref][0]; ft = ft.astype('datetime64[us]')
    for tt, v in zip(ft, fv):
        if tt > st[-1]: continue
        i = np.searchsorted(st, tt)
        if i >= st.size or st[i] != tt: continue
        s = vals[j, i]
        kind = 'nan' if np.isnan(s) else ('diff' if abs(s - v) > 1e-6 else 'same')
        rows.append((ref, tt, v, s, kind))
c = collections.Counter(k for *_, k in rows)
print('hours compared', len(rows), dict(c))
bad = [x for x in rows if x[4] != 'same']
low = [x for x in bad if x[4] == 'diff' and x[3] < x[2]]; high = [x for x in bad if x[4] == 'diff' and x[3] > x[2]]
print('stored LOW', len(low), '| stored HIGH', len(high), '| stored NaN', c['nan'])
hod = collections.Counter(str(x[1])[11:13] for x in low)
print('LOW by UTC hour:', dict(sorted(hod.items())))
age_d = collections.Counter(int((now - x[1]) / np.timedelta64(1, 'D')) for x in low)
print('LOW by age (days):', dict(sorted(age_d.items())))
print('LOW stored values:', collections.Counter(float(x[3]) for x in low).most_common(5))
for x in sorted(bad, key=lambda x: x[1])[:10]: print('  ', x[0], str(x[1])[:13], 'ecan', x[2], 'stored', x[3], x[4])
for x in sorted(high, key=lambda x: x[1])[:6]: print('  HIGH', x[0], str(x[1])[:13], 'ecan', x[2], 'stored', x[3])
np.savez(sys.argv[1], ref=np.array([x[0] for x in bad]), t=np.array([x[1] for x in bad]), ecan=np.array([x[2] for x in bad]), stored=np.array([x[3] for x in bad]), kind=np.array([x[4] for x in bad]))
