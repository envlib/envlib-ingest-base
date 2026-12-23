"""HRC's primary Rain6 series against `Rainfall (backup)` at every open MWRC gauge, 2026-12-08 to 12-22 NZST."""
import json,urllib.parse as up,urllib.request,xml.etree.ElementTree as ET,concurrent.futures as cf,statistics as st
B='https://hilltopserver.horizons.govt.nz/data.hts?Service=Hilltop&Request=GetData'
C=json.load(open('census.json')); S,L=C['sites'],C['lists']
own=sorted(n for n in L if S[n].get('RecordingAuthority1')=='MWRC' and S[n].get('DataLicense')=='CC BY 4.0' and any(any(q=='Rainfall' for q,_ in d['m']) and d['to']>='2026-11-23' for d in L[n]))
def tot(j):
    n,m=j
    r=ET.fromstring(urllib.request.urlopen(B+f'&Site={up.quote(n)}&Measurement={up.quote(m)}&From=2026-12-08&To=2026-12-22',timeout=60).read())
    v=[float(e.findtext('I1')) for e in r.iter('E')]; return (sum(v),len(v)) if v else None
J=[(n,m) for n in own for m in('Rainfall','Rainfall (backup)')]
with cf.ThreadPoolExecutor(2) as p: R=dict(zip(J,p.map(tot,J)))
P=[(n,R[n,'Rainfall'],R[n,'Rainfall (backup)']) for n in own]
b=[(n,x[0],y[0]) for n,x,y in P if x and y]
print('gauges',len(own),'primary data',sum(bool(x) for _,x,_ in P),'with backup data',len(b),'median primary',st.median(x for _,x,_ in b),'median backup',st.median(y for _,_,y in b))
c=[(n,round(x,1),round(y,1)) for n,x,y in b if abs(x-y)<=max(2,.15*max(x,y))]; print('agree within 15% or 2 mm',len(c))
print('disagree',[(n,round(x,1),round(y,1)) for n,x,y in b if abs(x-y)>max(2,.15*max(x,y))])
print('primary zero/dry',[(n,x[0],y and round(y[0],1)) for n,x,y in P if x and x[0]<1]); print('no backup',[n for n,x,y in P if not y])
