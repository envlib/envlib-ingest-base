import json, sys, collections, time
import numpy as np
from envlib_ingest_base import hilltop
src = hilltop.HilltopSource('https://hilltop.gw.govt.nz/', 'data.hts')
p = json.load(open('gwrc-profile.json'))['rain']
starts = collections.Counter(); rows = []
for sid, r in p.items():
    if r.get('silences_over_2h', 0) == 0: continue
    df = src.ht.get_data(r['name'], 'Rainfall', from_date='2026-11-25 00:00', to_date='2026-12-09 10:00', raise_errors=True)
    t = np.sort(df['Time'].to_numpy().astype('datetime64[m]'))
    d = np.diff(t).astype('int64')
    for i in np.nonzero(d > 120)[0]:
        rows.append((r['name'], str(t[i]), str(t[i+1]), round(d[i]/60, 1)))
        starts[str(t[i])[:13]] += 1
    time.sleep(0.2)
json.dump(rows, open('gwrc-silences.json', 'w'), indent=0)
print('silence start hour (NZST) -> gauges'); [print(' ', k, n) for k, n in sorted(starts.items()) if n >= 3]
print('lengths h', collections.Counter(int(x[3]) for x in rows).most_common(12))
