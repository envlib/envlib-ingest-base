import json,collections,datetime as dt,urllib.parse as up,urllib.request,concurrent.futures as cf,xml.etree.ElementTree as ET
B='https://hilltopserver.horizons.govt.nz/data.hts?Service=Hilltop&Request=GetData'
C=json.load(open('census.json')); S,L=C['sites'],C['lists']
def g(n,m,a,b):
    try: r=ET.fromstring(urllib.request.urlopen(B+f'&Site={up.quote(n)}&Measurement={up.quote(m)}&From={up.quote(a)}&To={up.quote(b)}',timeout=60).read())
    except Exception as e: return None
    return [(dt.datetime.fromisoformat(e.findtext('T')),e.findtext('I1')) for e in r.iter('E')]
jobs=[(n,m) for m in('Flow','Stage') for n,v in L.items() for d in v if any(q==m for q,_ in d['m']) and d['to']>='2026-11-23']
def one(j):
    E=g(*j,'2026-12-21 00:00','2026-12-21 12:00')
    if not E or len(E)<3: return j,None,0
    gp=collections.Counter(round((b[0]-a[0]).total_seconds()/60,1) for a,b in zip(E,E[1:])); return j,gp.most_common(1)[0][0],len(E)
t=dt.datetime.now()
with cf.ThreadPoolExecutor(2) as p: R=list(p.map(one,jobs))
for m in('Flow','Stage'):
    c=collections.Counter(s for (n,k),s,_ in R if k==m); print(m,sorted(c.items(),key=lambda x:-x[1])); print('  not 5/10:',[(n,s) for (n,k),s,_ in R if k==m and s not in(5.0,10.0)])
json.dump(R,open('steps.json','w'))
def dst(j):
    o=[]
    for d in('2026-09-27','2026-04-05'):
        E=g(*j,d+' 00:00',d+' 05:00') or []; gp=[(b[0]-a[0]).total_seconds()/60 for a,b in zip(E,E[1:])]
        o.append((len(E),max(gp,default=0),sum(x<=0 for x in gp)))
    return j,o
five=[j for j,s,_ in R if s in(5.0,10.0) and j[1]=='Stage'][::6]
with cf.ThreadPoolExecutor(2) as p: D=list(p.map(dst,five))
print('DST sites',len(D),'(n, max step min, backward) Sep / Apr:',collections.Counter((a[1],a[2],b[1],b[2]) for _,(a,b) in D)); print([(j[0],o) for j,o in D if o[0][1]>=30 or o[1][1]>=30 or o[0][2] or o[1][2]]); print((dt.datetime.now()-t).seconds,'s')
