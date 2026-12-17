"""Is WCRC's Reefton @ Township (1842) the same gauge as ESNZ's Reefton (reefton_nw, 0.14 km away)? Read-only.

WCRC's hourly rain is computed from the raw cache by the runner's own rule (`runner.dataset_values`, WCRC's config:
events, max_gap 7 h). ESNZ's hourly rain is read from envlib's restricted catalogue (public URL, no credentials).
Compares the hours both hold: totals, the share of hours that agree within one tip, wet-hour agreement, and the
sum of squared differences at lags -2..+2 h (a timing offset shows as a minimum away from 0).

    uv run python planning/wcrc/reefton_compare.py ../envlib-ingest-wcrc/config.py
"""

import glob
import pathlib
import sys

import envlib
import numpy as np

from envlib_ingest_base import hilltop_council, runner

RESTRICTED = 'https://b2.envlib.xyz/file/envlib/envlib-restricted/catalogue'
ESNZ_DATASET = 'a341d4999ee766248f744935'  # the overlap command's nearest entry (rain-overlap.json)
ESNZ_REF = 'reefton_nw'
WCRC_REF = '1842'

config = hilltop_council.load_config(sys.argv[1])
cache = pathlib.Path(config.CACHE_DIR).expanduser() / 'hilltop.wcrc.govt.nz_data.hts' / 'rainfall%20%28raw%29' / WCRC_REF
parts = [np.load(f) for f in sorted(glob.glob(str(cache / '*.npz')))]
t = np.concatenate([p['t'] for p in parts]).astype('datetime64[us]')
v = np.concatenate([p['v'] for p in parts])
q = np.concatenate([p['q'] for p in parts])
order = np.argsort(t, kind='stable')
t, v, q = t[order], v[order], q[order]
cfg = config.DATASETS['precipitation']
wt, wv = runner.dataset_values(config, cfg, WCRC_REF, t, v, q)[:2]
print(f'WCRC {WCRC_REF}: {t.size} raw readings {t[0]} .. {t[-1]}; {wt.size} hours stored, {np.nansum(wv):.1f} mm')

entry = next(e for e in envlib.Catalogue(RESTRICTED).query(owner='esnz', variable='precipitation')
             if e.metadata.get('dataset_id') == ESNZ_DATASET)
print('ESNZ entry:', entry.metadata.get('frequency_interval'), entry.metadata.get('aggregation_statistic'),
      entry.metadata.get('time_start'), '..', entry.metadata.get('time_end'))
with entry.open() as ds:
    refs = np.array([str(r) for r in ds['station_ref'].data])
    idx = np.flatnonzero(refs == ESNZ_REF)
    print('ESNZ points with ref', ESNZ_REF, ':', idx.tolist(), '; dims', ds['precipitation'].coord_names)
    times = np.asarray(ds['time'].data).astype('datetime64[us]')
    sel = (times >= wt[0]) & (times <= wt[-1])
    lo, hi = np.flatnonzero(sel)[[0, -1]]
    assert tuple(ds['precipitation'].coord_names) == ('point', 'time'), ds['precipitation'].coord_names
    # each point's whole record (one station, small), then the window by position
    rows = [np.asarray(ds['precipitation'][int(i):int(i) + 1].data, dtype='float64').reshape(-1) for i in idx]
    assert all(r.size == times.size for r in rows), ([r.size for r in rows], times.size)
    ev = np.stack([r[lo:hi + 1] for r in rows], axis=1)
et = times[lo:hi + 1]
if ev.shape[1] > 1:  # a moved station: take the point with the most values in the window
    ev = ev[:, [int(np.argmax(np.isfinite(ev).sum(0)))]]
ev = ev[:, 0]
print(f'ESNZ {ESNZ_REF}: {np.isfinite(ev).sum()} hours with a value in the window, {np.nansum(ev):.1f} mm')

w = dict(zip(wt.tolist(), wv.tolist(), strict=True))
e = dict(zip(et.tolist(), ev.tolist(), strict=True))
common = sorted(k for k in w if k in e and np.isfinite(w[k]) and np.isfinite(e[k]))
a = np.array([w[k] for k in common])
b = np.array([e[k] for k in common])
d = a - b
print(f'\nhours both hold: {len(common)}; WCRC {a.sum():.1f} mm, ESNZ {b.sum():.1f} mm (ratio {a.sum() / b.sum():.3f})')
print(f'|diff| <= 0.25 mm: {np.mean(np.abs(d) <= 0.25):.1%}; <= 0.55 mm: {np.mean(np.abs(d) <= 0.55):.1%}')
wet_a, wet_b = a > 0, b > 0
print(f'wet hours: WCRC {wet_a.sum()}, ESNZ {wet_b.sum()}, both {(wet_a & wet_b).sum()}')
print(f'Pearson r of hourly values: {np.corrcoef(a, b)[0, 1]:.3f}')
print('largest differences (hour, WCRC, ESNZ):')
for i in np.argsort(-np.abs(d))[:8]:
    print(f'  {common[i]}  {a[i]:6.1f}  {b[i]:6.1f}')
print('sum of squared differences by lag (WCRC shifted by k hours):')
H = np.timedelta64(1, 'h').astype('timedelta64[us]')
for k in range(-2, 3):
    pairs = [(w[x], e[x + k * H]) for x in w if (x + k * H) in e and np.isfinite(w[x]) and np.isfinite(e[x + k * H])]
    p = np.array(pairs)
    print(f'  {k:+d} h: n {len(p)}, SSD {np.sum((p[:, 0] - p[:, 1]) ** 2):.1f}')
# daily totals (UTC days) where both are complete
days = {}
for k in common:
    days.setdefault(np.datetime64(k, 'D'), []).append(k)
full = [dd for dd, ks in days.items() if len(ks) == 24]
da = np.array([sum(w[k] for k in days[dd]) for dd in full])
db = np.array([sum(e[k] for k in days[dd]) for dd in full])
print(f'\nwhole UTC days both hold: {len(full)}; daily totals WCRC {da.sum():.1f}, ESNZ {db.sum():.1f}; '
      f'days within 1 mm: {np.mean(np.abs(da - db) <= 1.0):.1%}')
