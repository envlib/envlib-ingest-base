"""ES's hourly flow and stage (the gate's dump of the local build) against an independent mean of ES's raw readings:
for each hour [L, L + 1 h] that has a raw reading exactly at L and at L + 1 h and no spacing over 15 min inside it, the
trapezoid integral of the readings divided by 1 h. Written apart from the
toolkit's resampler, so a factor, encoding, label or integration error in envlib shows as a difference. Hours without
readings at both ends are not judged (the toolkit's boundary interpolation is not restated here).
    uv run python raw_mean_check.py GATE_DIR SINCE [--shift-label]   (from envlib-ingest-es)
--shift-label compares each envlib hour with the raw mean of the hour before: it must fail (the check's own test)."""
import pathlib
import sys

import numpy as np

from envlib_ingest_base import hilltop

G = pathlib.Path(sys.argv[1]).expanduser()
SINCE = np.datetime64(sys.argv[2])
SHIFT = '--shift-label' in sys.argv
SRV = 'odp.es.govt.nz_data.hts'
H = np.timedelta64(1, 'h')
fails = 0
# The raw cache holds values already in the dataset's units: the source applies the unit table (stage mm -> m) before
# caching (ES serves 469705 mm at Oreti River at Three Kings, and the cache returns 469.705). A first run that scaled
# stage again by 0.001 failed every stage hour by a factor of 1000: the check's defect, fixed here.
for name, meas, factor, step in (('streamflow', 'Flow', 1.0, 0.0001), ('gage_height', 'Water Level', 1.0, 0.001)):
    z = np.load(G / 'dump' / f'{name}.npz')
    times = z['time'].astype('datetime64[us]')
    judged = differ = 0
    worst = []
    for i, ref in enumerate(z['station_ref']):
        rt, rv, _q = hilltop.read_record('~/data/hilltop-cache', SRV, meas, str(ref))
        if rt.size == 0:
            continue
        rt = rt.astype('datetime64[us]')
        pos = {t: k for k, t in enumerate(rt)}
        for k, L in enumerate(times):
            if L < SINCE or k == times.size - 1 or np.isnan(z['values'][i, k]):
                continue
            Lr = L - H if SHIFT else L
            a, b = pos.get(Lr), pos.get(Lr + H)
            if a is None or b is None:
                continue
            t = rt[a:b + 1]
            v = rv[a:b + 1] * factor
            if np.any(np.diff(t) > np.timedelta64(15, 'm')) or np.isnan(v).any():
                continue
            secs = np.diff(t).astype('timedelta64[us]').astype('int64') / 1e6
            mean = float(np.sum((v[1:] + v[:-1]) / 2 * secs) / 3600)
            judged += 1
            d = abs(mean - float(z['values'][i, k]))
            if d > step / 2 + 1e-9:
                differ += 1
                worst.append((d, str(ref), str(z['station_name'][i]), str(L), mean, float(z['values'][i, k])))
    fails += differ > 0 or judged == 0
    print(f'{name}: {judged} hours judged, {differ} differ by more than half a stored step ({step / 2})')
    for w in sorted(worst, reverse=True)[:5]:
        print('   ', w)
print('FAIL' if fails else 'PASS')
sys.exit(1 if fails else 0)
