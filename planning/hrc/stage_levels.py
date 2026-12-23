import json,datetime as dt,urllib.parse as up,urllib.request,xml.etree.ElementTree as ET
B='https://hilltopserver.horizons.govt.nz/data.hts?Service=Hilltop&Request=GetData'
C=json.load(open('census.json')); S,L=C['sites'],C['lists']
def g(n,m,a,b):
    r=ET.fromstring(urllib.request.urlopen(B+f'&Site={up.quote(n)}&Measurement={up.quote(m)}&From={up.quote(a)}&To={up.quote(b)}',timeout=60).read()); return {e.findtext('T'):float(e.findtext('I1')) for e in r.iter('E')}
print('stage by value (m), 2026-12-21 00:00-00:30'); V={}
for n,v in L.items():
    if S[n].get('RecordingAuthority1')=='MWRC' and any(any(q=='Stage' for q,_ in d['m']) and d['to']>='2026-12-21' for d in v):
        try: x=g(n,'Stage','2026-12-21 00:00','2026-12-21 00:30')
        except Exception: x={}
        if x: V[n]=max(x.values())/1000
s=sorted(V.items(),key=lambda x:x[1]); print(len(V),'min',s[:6],'\n max',s[-20:])
for a,b in(('Aohanga at Owahanga Station','Owahanga at Owahanga Station'),('Manganui o te Ao at Ashworth','Manganuioteao at Ashworth')):
    print('##',a,'|',b,S[a].get('SiteID'),S[b].get('SiteID'))
    for n in(a,b): print('  ',n,[(d['ds'],d['frm'][:10],d['to']) for d in L[n] if d['ts']=='StdSeries' and any(q in('Flow','Rainfall','Stage') for q,_ in d['m'])])
    x,y=(g(n,'Flow','2026-12-10 00:00','2026-12-12 00:00') for n in(a,b)); c=set(x)&set(y); print('   common',len(c),'of',len(x),len(y),'different',sum(x[k]!=y[k] for k in c))
