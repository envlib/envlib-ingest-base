"""One real GetData per newly visible kind, through both prototype paths. One or two requests per kind."""
import concurrent.futures as cf,json,sys,time
sys.path.insert(0,'new'); sys.dont_write_bytecode=True
import pandas as pd
from hilltoppy import web_service as ws, mountain_top as mt
B=dict(gdc='http://hilltop.gdc.govt.nz/',gwrc='https://hilltop.gw.govt.nz/',tdc='http://envdata.tasman.govt.nz/',trc='https://extranet.trc.govt.nz/getdata/',es='http://odp.es.govt.nz/',hrc='https://hilltopserver.horizons.govt.nz/')
jobs=[]
for c in 'gdc gwrc tdc trc'.split():
    seen=set(); o=json.load(open(c+'.old.json'))['out']; n=json.load(open(c+'.new.json'))['out']
    for s,rs in n.items():
        have={r['MeasurementName'] for r in o.get(s,[])}
        for r in sorted(rs,key=lambda r:r['To'] or '',reverse=True):
            k=(r['TSType'],r['DataType'],r['Interpolation'],'VM' if r.get('VMStart') else 'raw')
            if r['MeasurementName'] not in have and k not in seen: seen.add(k); jobs.append((c,s,r['MeasurementName'],r['To'],k))
jobs.append(('hrc','Mangahao at Kakariki','Rainfall',None,('Rain6',)))
def one(j):
    c,s,m,to,k=j; out=[]; end=pd.Timestamp(to) if to else pd.Timestamp('2026-12-22'); f=str(end-pd.Timedelta(days=2))
    if 'GaugingResults' in k: f=str(end-pd.Timedelta(days=900))
    for nm,fn in (('class',lambda: C[c]._get_data_single(s,m,from_date=f,to_date=str(end),raise_errors=True)),('ws',lambda: ws.get_data(B[c],'data.hts',s,m,from_date=f,to_date=str(end)))):
        try: d=fn(); out.append(f"{nm}: {len(d)} rows {d['Value'].tolist()[-2:] if 'Value' in d else list(d.columns)}")
        except Exception as e: out.append(f'{nm}: {type(e).__name__} {str(e)[:110]}')
    return c,k,s[:40],m,out
C={}
class H(mt.Hilltop):
    def __init__(self,c): self.base_url=B[c]; self.hts='data.hts'; self.timeout=40; self._requests_kwargs={}; self._measurements={}; self.available_sites=[j[1] for j in jobs if j[0]==c]
for c in B: C[c]=H(c)
g={c:[j for j in jobs if j[0]==c] for c in B}
def srv(c): return [one(j) for j in g[c]]
with cf.ThreadPoolExecutor(6) as p:
    for rs in p.map(srv,B):
        for r in rs: print(*r[:4],'\n    ',r[4])
