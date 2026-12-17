"""WCRC's hourly flow and stage (the gate's dump of the local build) against an independent mean of WCRC's raw readings:
for each hour [L, L + 1 h] that has a raw reading exactly at L and at L + 1 h and no spacing over 15 min inside it, the
trapezoid integral of the readings divided by 1 h. ES's check (planning/es-wcrc/raw_mean_check.py), with each site read
under the measurement name recorded for it in WCRC's stations.py (MEASUREMENTS). Written apart from the
toolkit's resampler, so a factor, encoding, label, integration or sensor-choice error in envlib shows as a difference.
Hours without readings at both ends are not judged (the toolkit's boundary interpolation is not restated here).
    uv run python raw_mean_check.py GATE_DIR SINCE [--shift-label]   (from envlib-ingest-wcrc)
--shift-label compares each envlib hour with the raw mean of the hour before: it must fail (the check's own test)."""
import pathlib
import sys

import numpy as np

from envlib_ingest_base import hilltop_council

import config

G = pathlib.Path(sys.argv[1]).expanduser()
SINCE = np.datetime64(sys.argv[2])
SHIFT = '--shift-label' in sys.argv
# --raw-stamps reads the cache's own stamps (the server's offset, no SITE_CLOCKS): the check's failing test since
# toolkit 0.14.0 (review wcrc-clocks-plan-1, finding 8: the first version read the cache directly)
RAW = '--raw-stamps' in sys.argv
SERIES = {'streamflow': 'flow', 'gage_height': 'stage'}
if RAW:
    config.SITE_CLOCKS = {}
adapter = hilltop_council.make_adapter(config)  # reads each site under its recorded name and on its own clock
for key in set(SERIES.values()):
    adapter.stations(key)
H = np.timedelta64(1, 'h')
fails = 0
# The raw cache holds values already in the dataset's units: the source applies the unit table (stage mm -> m) before
# caching (ES serves 469705 mm at Oreti River at Three Kings, and the cache returns 469.705). A first run that scaled
# stage again by 0.001 failed every stage hour by a factor of 1000: the check's defect, fixed here.
for name, factor, step in (('streamflow', 1.0, 0.0001), ('gage_height', 1.0, 0.001)):
    z = np.load(G / 'dump' / f'{name}.npz')
    times = z['time'].astype('datetime64[us]')
    judged = differ = 0
    worst = []
    for i, ref in enumerate(z['station_ref']):
        rt, rv, _q = adapter.record(SERIES[name], str(ref))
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
