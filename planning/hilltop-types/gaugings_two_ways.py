import json,sys,os,concurrent.futures as cf; sys.dont_write_bytecode=True; sys.path.insert(0,os.path.expanduser('~/git/hilltop-py'))
from hilltoppy import web_service as ws, mountain_top as mt; import pandas as pd
B=dict(gwrc='https://hilltop.gw.govt.nz/',tdc='http://envdata.tasman.govt.nz/',gdc='http://hilltop.gdc.govt.nz/',es='http://odp.es.govt.nz/')
def go(c):
    o=json.load(open(f'../types/{c}.new.json'))['out']; out=[]; n=0
    for s,rs in o.items():
        g=[r for r in rs if r['DataType']=='GaugingResults']
        if not g or n>=2: continue
        n+=1; h=mt.Hilltop.__new__(mt.Hilltop); h.base_url,h.hts,h.timeout,h._requests_kwargs,h._measurements,h.available_sites=B[c],'data.hts',60,{},{},[s]
        for r in g:
            m=r['MeasurementName']
            if not any(k in m for k in('Flow','Area','Deviation','Stage Change','Stg Change','Temp')): continue
            try: a=h.get_data(s,m); a=a.set_index('Time')['Value'] if 'Value' in a else pd.Series(dtype=float)
            except Exception as e: a=type(e).__name__
            try: b=ws.get_data(B[c],'data.hts',s,m); b=pd.to_numeric(b.set_index('Time')['Value'],errors='coerce') if 'Value' in b else pd.Series(dtype=float)
            except Exception as e: b=type(e).__name__+' '+str(e)[:40]
            if isinstance(a,str) or isinstance(b,str): out.append((c,s[:30],m,'VM' if r.get('VMStart') else 'raw',a if isinstance(a,str) else len(a),b if isinstance(b,str) else len(b))); continue
            j=pd.concat([a[~a.index.duplicated()],b[~b.index.duplicated()]],axis=1,keys=['a','b']).dropna(); out.append((c,s[:30],m,'VM' if r.get('VMStart') else 'raw','class',len(a),'function',len(b),'neg in function',int((b<0).sum()),'max diff',None if j.empty else round(float((j.a-j.b).abs().max()),3),'sample',[tuple(x) for x in j.tail(2).round(4).values.tolist()]))
    return out
with cf.ThreadPoolExecutor(4) as p:
    for r in p.map(go,B):
        for x in r: print(*x)
