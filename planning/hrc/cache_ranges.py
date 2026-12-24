"""HRC's raw cache against the datasets' limits: per series, the sites with values outside them, the highest and lowest sites, the
sites that stopped or log little, and the rain totals. The cache already holds m3/s and m, so no unit factor is applied here.

    python cache_ranges.py      (from envlib-ingest-hrc, after `hilltop_council assess`; output of 2026-12-24 in ranges.txt)
"""
import json
import numpy as np
from envlib_ingest_base import hilltop, hilltop_council as hc
c=hc.load_config('config.py'); srv=hilltop.server_key(c.BASE_URL,c.HTS)
a=json.load(open('assessment/assessment.json'))
for key,s in c.SERIES.items():
    lo,hi={'flow':(0,20000),'stage':(-5,1000),'rain':(0,1000)}[key]; R=[]
    for sid,st in a['sites'].items():
        if s['measurement'] not in st['measurements']: continue
        try: t,v,q=hilltop.read_record(c.CACHE_DIR,srv,s['measurement'],sid)
        except Exception as e: print(key,sid,st['name'],type(e).__name__,str(e)[:80]); continue
        w=v[np.isfinite(v)]
        if not w.size: print(key,sid,st['name'],'no values'); continue
        R.append((sid,st['name'],w.size,float(w.min()),float(np.median(w)),float(w.max()),int(((w<lo)|(w>hi)).sum()),str(t[-1])[:16],float(np.median(np.diff(t).astype(float))/6e7),float(w.sum())))
    print('==',key,len(R),'out of bounds:'); [print('  ',r) for r in R if r[6]]
    print(' highest'); [print('  ',r[:6]) for r in sorted(R,key=lambda r:-r[5])[:6]]
    print(' lowest'); [print('  ',r[:6]) for r in sorted(R,key=lambda r:r[3])[:5]]
    print(' not recent / few'); [print('  ',r) for r in R if r[7]<'2026-12-22' or r[2]<800]
    if key=='rain': print(' sums'); [print('  ',r[0],r[1],round(r[9],1)) for r in sorted(R,key=lambda r:r[9])[:8]+sorted(R,key=lambda r:-r[9])[:5]]
