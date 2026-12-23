import json,tomllib,pathlib,requests,urllib.parse as up,urllib.request,xml.etree.ElementTree as ET,datetime as dt,collections,sys
import numpy as np
a=tomllib.loads(pathlib.Path('~/.envlib/restricted-api.toml').expanduser().read_text())['access']
H={'CF-Access-Client-Id':a['client_id'],'CF-Access-Client-Secret':a['client_secret']}
rows=[r for r in json.load(open('rain-overlap.json'))['rows'] if r['usable'] and r['km'] is not None][:9]
B='https://hilltopserver.horizons.govt.nz/data.hts?Service=Hilltop&Request=GetData'
def hrc(n):
    r=ET.fromstring(urllib.request.urlopen(B+f'&Site={up.quote(n)}&Measurement=Rainfall&From=2026-12-08%2012:00&To=2026-12-22%2012:00',timeout=60).read()); o=collections.defaultdict(float)
    for e in r.iter('E'):
        t=dt.datetime.fromisoformat(e.findtext('T'))-dt.timedelta(hours=12,microseconds=1); o[t.replace(minute=0,second=0,microsecond=0)]+=float(e.findtext('I1'))
    return o
def env(s):
    base,h=(a['url'].rstrip('/'),H) if s['catalogue']=='restricted' else ('https://api.envlib.xyz',{})
    j=requests.get(f"{base}/collections/{s['dataset_id']}/locations?f=json",headers=h,timeout=40).json()
    f=[f for f in j['features'] if f['properties'].get('station_ref')==s['ref']]
    c=requests.get(f"{base}/collections/{s['dataset_id']}/locations/{f[0]['id']}",params={'datetime':'2026-12-08T00:00:00Z/2026-12-21T23:00:00Z','f':'CoverageJSON'},headers=h,timeout=40).json()
    c=c['coverages'][0] if 'coverages' in c else c
    k=[k for k in c['ranges'] if 'quality' not in k][0]
    return {dt.datetime.fromisoformat(t.rstrip('Z')):v for t,v in zip(c['domain']['axes']['t']['values'],c['ranges'][k]['values']) if v is not None}
for r in rows:
    s=r['nearest']
    try: x,y=hrc(r['name']),env(s)
    except Exception as e: print(r['name'],s['name'],'ERR',type(e).__name__,str(e)[:100]); continue
    k=sorted(y); u=np.array([x.get(t,0) for t in k]); v=np.array([y[t] for t in k])
    cor=lambda l: round(float(np.corrcoef(u[max(0,l):len(u)+min(0,l)],v[max(0,-l):len(v)-max(0,l)])[0,1]),2)
    print(f"{r['km']:5.1f} km {r['name']} | {s['owner']} {s['name']}: HRC {u.sum():.1f} mm, other {v.sum():.1f} mm, {len(k)} h; corr at lag -1/0/+1 h",cor(-1),cor(0),cor(1))
