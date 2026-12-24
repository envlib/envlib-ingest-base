import json, glob
from envlib_ingest_base import hilltop_council as hc
rows=json.load(open(sorted(glob.glob('cache/data.ecan.govt.nz/rainfall/sites-*.json'))[-1])); st=hc.envlib_rain_stations(hc.PUBLIC_API,{},owners_excluded={'ecan'},label='commons')
g=[{'site_id':k,'name':r['SiteName'],'lon':r['lon'],'lat':r['lat'],'authority':r['RecordingAuthority1'],'usable':r['RecordingAuthority1'].upper()=='ECAN'} for k,r in rows.items()]
o=hc.nearest(g,st); print(len(st),'other-owner stations'); near=[r for r in o if json.dumps(r) and min([v for k,v in r.items() if k.endswith('km') and v is not None] or [99])<=2]; print(json.dumps(near[:12],default=str,indent=0)[:3500]); print(o[0].keys())
