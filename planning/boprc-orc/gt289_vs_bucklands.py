"""Is ORC's rain gauge GT289 (Karitane Soils) FENZ's Bucklands (`bucklands_hv`, 1.09 km away; `hilltop_council
overlap`, 2026-12-21)? Hour by hour over ORC's 60-day cache: GT289 summed as ORC's dataset will sum it (events,
max_gap 90 min), against FENZ's hourly precipitation in the commons. The same gauge would agree hour for hour; two
gauges a kilometre apart differ in timing and totals.

    uv run --project ~/git/envlib-repos/ingest/envlib-ingest-orc python gt289_vs_bucklands.py
"""

import numpy as np

import envlib
from envlib_ingest_base import hilltop, hilltop_council, resample

ORC = hilltop_council.load_config(
    __import__('pathlib').Path('~/git/envlib-repos/ingest/envlib-ingest-orc/config.py').expanduser())
t, v, _q = hilltop.read_record(ORC.CACHE_DIR, hilltop_council.server_key(ORC), 'Rainfall.Master', 'GT289')
lt, lv = resample(t, v, statistic='sum', freq='1h', events=True, max_gap='90min')
orc = {a.astype('datetime64[h]'): b for a, b in zip(lt, lv, strict=True)}

ref = next(d for d in envlib.Catalogue().datasets if d.metadata.get('dataset_id') == '6edf6b048d948da10bf6ba9e')
with ref.open() as ds:
    refs = [str(x) for x in ds['station_ref'].data]
    i = refs.index('bucklands_hv')
    tt = np.asarray(ds['time'].data).astype('datetime64[h]')
    i0, i1 = int(np.searchsorted(tt, min(orc))), int(np.searchsorted(tt, max(orc), side='right'))
    print('dims', ds['precipitation'].coord_names)
    fv = np.asarray(ds['precipitation'][i, i0:i1].data, 'float64').ravel()
fenz = {a: b for a, b in zip(tt[i0:i1], fv, strict=True) if np.isfinite(b)}

both = sorted(set(orc) & set(fenz))
a = np.array([orc[h] for h in both])
b = np.array([fenz[h] for h in both])
wet = (a > 0) | (b > 0)
print(f'hours both hold: {len(both)} ({str(both[0])} .. {str(both[-1])})')
print(f'totals: GT289 {a.sum():.1f} mm, Bucklands {b.sum():.1f} mm')
print(f'hours wet at either: {int(wet.sum())}; wet at both: {int(((a > 0) & (b > 0)).sum())}; '
      f'equal within 0.1 mm among wet hours: {int((np.abs(a - b)[wet] <= 0.1).sum())}')
print(f'correlation of hourly totals: {np.corrcoef(a, b)[0, 1]:.3f}')
for lag in (-2, -1, 1, 2):
    sh = np.array([orc.get(h + np.timedelta64(lag, 'h'), np.nan) for h in both])
    ok = np.isfinite(sh)
    print(f'  GT289 shifted {lag:+d} h: correlation {np.corrcoef(sh[ok], b[ok])[0, 1]:.3f}')
