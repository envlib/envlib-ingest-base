import json,re,collections,datetime as dt,statistics as st,urllib.parse as up,urllib.request,concurrent.futures as cf,xml.etree.ElementTree as ET,os
B='https://hilltopserver.horizons.govt.nz/data.hts?Service=Hilltop&Request='
S={}
for f in ['Flow','Stage','Rainfall','Rainfall%20%5BRainfall%5D']:
    for s in ET.parse(f'sl_{f}.xml').getroot().iter('Site'): S.setdefault(s.get('Name'),{c.tag:c.text for c in s})
def one(n):
    for k in range(2):
        try: r=ET.fromstring(urllib.request.urlopen(B+'MeasurementList&Site='+up.quote(n),timeout=60).read()); break
        except Exception as e: r=None
    if r is None: return n,None
    return n,[dict(ds=d.get('Name'),ts=d.findtext('TSType'),dt=d.findtext('DataType'),ip=d.findtext('Interpolation'),frm=d.findtext('From'),to=d.findtext('To'),m=[(m.findtext('RequestAs'),m.findtext('Units')) for m in d.iter('Measurement')]) for d in r.iter('DataSource')]
t=dt.datetime.now()
with cf.ThreadPoolExecutor(2) as p: out=dict(p.map(one,sorted(S)))
json.dump({'sites':S,'lists':out},open('census.json','w'))
print('sites',len(S),'failed',[n for n,v in out.items() if v is None],(dt.datetime.now()-t).seconds,'s')
c=collections.Counter(d['dt'] for v in out.values() for d in v or []); print(c)
for m in ('Flow','Stage','Rainfall','Rainfall [Rainfall]'):
    rows=[(n,d,u) for n,v in out.items() for d in v or [] for q,u in d['m'] if q==m]
    act=[x for x in rows if x[1]['to']>='2026-11-23']
    print('##',m,'rows',len(rows),'active',len(act),collections.Counter((d['dt'],d['ds'],d['ip'],d['ts'],u) for _,d,u in act).most_common(6))
    print('  active auth/lic',collections.Counter((S[n].get('RecordingAuthority1'),S[n].get('DataLicense')) for n,_,_ in act).most_common())
    print('  inactive',[(n,d['to'][:10]) for n,d,_ in rows if d['to']<'2026-11-23'])
    now=max(d['to'] for _,d,_ in act); print('  newest',now,' lag h',collections.Counter(min(48,int((dt.datetime(2026,12,23,12)-dt.datetime.fromisoformat(d['to'])).total_seconds()//3600)) for _,d,_ in act))
    print('  From years',collections.Counter(d['frm'][:7] for _,d,_ in act).most_common(5))
