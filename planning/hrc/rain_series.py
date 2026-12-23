import json,collections,datetime as dt,urllib.parse as up,urllib.request,xml.etree.ElementTree as ET,concurrent.futures as cf
B='https://hilltopserver.horizons.govt.nz/data.hts?Service=Hilltop&Request=GetData'
C=json.load(open('census.json')); S,L=C['sites'],C['lists']
def g(n,m,a='2026-12-08 00:00',b='2026-12-22 00:00',x=''):
    try: r=ET.fromstring(urllib.request.urlopen(B+f'&Site={up.quote(n)}&Measurement={up.quote(m)}&From={up.quote(a)}&To={up.quote(b)}'+x,timeout=60).read())
    except Exception as e: return 'ERR '+str(e)[:80],[]
    d=r.find('.//DataSource'); h=None if d is None else (d.get('Name'),d.find('DataType').attrib if d.find('DataType') is not None else {},d.findtext('DataType'),d.findtext('.//Units'))
    return (h or (r.findtext('Error') or 'none')),[(dt.datetime.fromisoformat(e.findtext('T')),float(e.findtext('I1') or 'nan')) for e in r.iter('E')]
own=[n for n in L if S[n].get('RecordingAuthority1')=='MWRC' and any(d['dt']=='Rain6' and d['to']>='2026-11-23' for d in L[n])]
print('rain datasources (StdSeries) at',len(own),'MWRC Rain6 sites:',collections.Counter((d['ds'],d['dt'],'active' if d['to']>='2026-11-23' else 'old') for n in own for d in L[n] if d['ts']=='StdSeries' and 'rain' in d['ds'].lower()).most_common())
def hours(E):
    o=collections.defaultdict(float)
    for t,v in E: o[(t-dt.timedelta(microseconds=1)).replace(minute=0,second=0,microsecond=0)]+=v
    return o
print('## both series at one site')
for n in sorted({n for n in S if sum(any(q==m for q,_ in d['m']) and d['to']>='2026-12-10' for d in L[n] for m in('Rainfall','Rainfall [Rainfall]'))>=2}):
    a,b=g(n,'Rainfall'),g(n,'Rainfall [Rainfall]'); 
    if not a[1] or not b[1]: print(n,S[n].get('RecordingAuthority1'),a[0],len(a[1]),b[0],len(b[1])); continue
    e=min(a[1][-1][0],b[1][-1][0]); s=max(a[1][0][0],b[1][0][0]); f=lambda E:[x for x in E if s<x[0]<=e]
    x,y=hours(f(a[1])),hours(f(b[1])); k=set(x)|set(y); print(n,S[n].get('RecordingAuthority1'),'| Rain6 n',len(a[1]),round(sum(x.values()),1),'mm | [Rainfall] n',len(b[1]),round(sum(y.values()),1),'mm | hours differing >0.05:',sum(abs(x[i]-y[i])>.05 for i in k),'of',int((e-s).total_seconds()/3600))
print('## Rain6 tips vs the server\'s own hourly and daily series')
for n in('Makino at Halcombe Road','Mangahao at Kakariki','Tamaki at Tamaki Reserve'):
    r=g(n,'Rainfall'); x=hours(r[1]); print(n,r[0],round(sum(x.values()),1),'mm')
    for m in('Hourly Rainfall [SCADA Rainfall]','Rainfall Total (1 Hour)','Rainfall Total (1 Day)','Rainfall (backup)'):
        q=g(n,m); print('    ',m,q[0],len(q[1]),'sum',round(sum(v for _,v in q[1] if v==v),1),q[1][5:7])
