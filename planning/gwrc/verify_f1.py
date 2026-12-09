import numpy as np
from envlib_ingest_base import hilltop, resample
src = hilltop.HilltopSource('https://hilltop.gw.govt.nz/', 'data.hts')
row = {'MeasurementName': 'Rainfall', 'factor': 1.0}
for site, a, b in (('Kopuaranga at Mauriceville', '2026-11-23T12:00', '2026-11-27T12:00'),
                   ('Parkvale Stream at Renalls Weir', '2026-11-27T00:00', '2026-12-08T12:00')):
    t, v, q, nc = src.fetch(site, row, np.datetime64(a), np.datetime64(b))
    print(f'== {site}: {t.size} readings, {int((v > 0).sum())} wet, {v.sum():.1f} mm')
    for g in ('2h', '3h', '4h'):
        lt, lv = resample(t, v, statistic='sum', freq='1h', events=True, max_gap=g)
        lt = np.asarray(lt); lv = np.asarray(lv)
        # wet hours in raw (right-closed) that are absent from the output
        hrs = np.unique((t.astype('datetime64[h]') + np.where(t == t.astype('datetime64[h]'), 0, 1).astype('timedelta64[h]'))[v > 0])
        out = set(lt.astype('datetime64[h]').tolist())
        lost = [str(h) for h in hrs if h.tolist() not in out]
        print(f'  max_gap {g}: {lt.size} hours stored, {lv.sum():.1f} mm; wet hour-ends absent (UTC): {lost}')
