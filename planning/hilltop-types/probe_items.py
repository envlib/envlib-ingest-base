import json,collections,concurrent.futures as cf,sys; sys.argv=['x']
exec(open('../types/names.py').read()); src=open('live.py').read().split('import json')[0]; exec(src)
B.update(gwrc='https://hilltop.gw.govt.nz/data.hts',trc='https://extranet.trc.govt.nz/getdata/data.hts',es='http://odp.es.govt.nz/data.hts')
pick={}
for c in N:
    o=json.load(open(f'../types/{c}.new.json'))['out']; it=collections.Counter(); low={x.lower() for x in N[c]}; seen=set(); pick[c]=[]
    for s,rs in o.items():
        for r in rs:
            if r['MeasurementName'].lower() in low: it[r.get('Item')]+=1
            k=(r['DataType'],r['TSType'],r.get('Item'))
            if r.get('Item') not in('1',None) and not r.get('VMStart') and k[0]!='WQData' and k[:2] not in seen and (r['To'] or '')>'2026-06': seen.add(k[:2]); pick[c].append((s,r['MeasurementName'],k,r['To']))
    print(c,'Item of configured rows',dict(it))
import datetime as dt
def f(c):
    out=[]
    for s,m,k,to in pick[c][:3]:
        a=dt.datetime.fromisoformat(to)
        try: out.append((c,k,m,gd(c,s,m,f'{(a-dt.timedelta(days=200)).isoformat()}/{to}')))
        except Exception as e: out.append((c,k,m,type(e).__name__))
    return out
with cf.ThreadPoolExecutor(7) as p:
    for r in p.map(f,pick):
        for x in r: print(*x)
