import sys,json,math,logging,concurrent.futures as cf,collections,statistics as st,numpy as np; sys.path.insert(0,'.')
import config; from envlib_ingest_base import hilltop
R=[f['properties']|dict(xy=f['geometry']['coordinates']) for f in json.load(open('assessment/sites-proposed.geojson'))['features']]
k=[r for r in R if r['series']=='rain' and r['config_now']=='kept']; s=hilltop.HilltopSource(config.BASE_URL,config.HTS); P=[np.datetime64(f'2026-{m:02d}-01') for m in(7,8,9,10,11,12)]+[np.datetime64('2026-12-23')]
d=lambda a,b: math.hypot((a[0]-b[0])*85,(a[1]-b[1])*111)
sus=['19352','390','39','581']+[r['site_id'] for r in k if 'Tukino' in r['name']]
want={}
for i in sus:
    r=next(q for q in k if q['site_id']==i); want[i]=r
    for q in sorted((q for q in k if q is not r),key=lambda q:d(r['xy'],q['xy']))[:3]: want[q['site_id']]=q
def f(i):
    try: t,v,_q,_c=s.fetch(want[i]['name'],{'MeasurementName':'Rainfall','factor':1.0},P[0],P[-1])
    except Exception as e: return i,str(e)[:60]
    return i,[round(float(v[(t>=a)&(t<b)].sum())) if ((t>=a)&(t<b)).any() else None for a,b in zip(P,P[1:])]
with cf.ThreadPoolExecutor(3) as p: T=dict(p.map(f,want))
print('months Jul Aug Sep Oct Nov Dec(1-23)')
for i in sus:
    r=want[i]; print('?',i,r['name'],r['altitude'],T[i])
    for q in sorted((q for q in k if q is not r),key=lambda q:d(r['xy'],q['xy']))[:3]: print('      ',round(d(r['xy'],q['xy']),1),'km',q['name'],q['altitude'],T[q['site_id']])
