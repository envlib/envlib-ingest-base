"""At WCRC sites serving two or more live sensors of one kind: the last 3 days of each, compared at shared stamps
(read-only GetData through the toolkit's HilltopSource). Prints per pair: shared stamps, median and max |diff|, and
the median of each."""
import sys
import numpy as np
from envlib_ingest_base import hilltop
src = hilltop.HilltopSource('https://hilltop.wcrc.govt.nz/', 'data.hts')
end = np.datetime64('2026-12-15T06:00', 'us'); start = end - np.timedelta64(3, 'D')
CASES = [
    ('Inangahua Rv @ Landing', ['Stage (radar)', 'Stage (bubbler 1)', 'Stage (bubbler 2)'], 'mm', 0.001),
    ('Kokatahi Rv @ Middle Branch Rd', ['Stage (radar)', 'Stage (bubbler 1)'], 'mm', 0.001),
    ('Karamea Rv @ Gorge WCRC', ['Stage (encoder)', 'Stage (bubbler 1)'], 'mm', 0.001),
    ('Mokihinui Rv @ Welcome Bay', ['Stage (bubbler 1)', 'Stage (bubbler 2)'], 'mm', 0.001),
    ('Buller Rv @ Woolfs', ['Flow (bubbler 1)', 'Flow (bubbler 2)'], 'm3/sec', 1.0),
    ('Inangahua Rv @ Landing', ['Flow (bubbler 1)', 'Flow (bubbler 2)'], 'm3/sec', 1.0),
    ('Karamea Rv @ Gorge WCRC', ['Flow (encoder)', 'Flow (bubbler 1)'], 'm3/sec', 1.0),
    ('Mokihinui Rv @ Welcome Bay', ['Flow (bubbler 1)', 'Flow (bubbler 2)'], 'm3/sec', 1.0),
]
for site, names, units, f in CASES:
    got = {}
    for n in names:
        t, v, _q, _nc = src.fetch(site, {'MeasurementName': n, 'factor': f}, start, end)
        got[n] = dict(zip(t.tolist(), v.tolist()))
        print(f'{site} | {n}: {t.size} readings, median {np.median(v) if v.size else float("nan"):.3f}')
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = got[names[i]], got[names[j]]
            common = sorted(set(a) & set(b))
            if not common:
                print(f'   {names[i]} vs {names[j]}: no shared stamps'); continue
            d = np.array([a[k] - b[k] for k in common])
            print(f'   {names[i]} - {names[j]}: {len(common)} shared, median {np.median(d):+.4f}, '
                  f'max |d| {np.abs(d).max():.4f}')
