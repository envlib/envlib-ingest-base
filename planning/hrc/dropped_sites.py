# Do other councils' SiteLists name flow/stage/rain sites whose MeasurementList (as hilltop-py parsed it) lacks the row?
import json,re,glob,os,sys,urllib.parse as up,xml.etree.ElementTree as ET,requests,concurrent.futures as cf
D=os.path.expanduser('~/data/hilltop-surveys/')
R=os.path.expanduser('~/git/envlib-repos/ingest/envlib-ingest-')
def conf(c):
    t=open(R+c+'/config.py').read(); return re.search(r"^BASE_URL = '([^']+)'",t,re.M).group(1),re.search(r"^HTS = '([^']+)'",t,re.M).group(1)
dirs=dict(gwrc='gwrc-2026-12-09',mdc='mdc-2026-12-07',tdc='tasman-2026-12-11',trc='trc-2026-12-11',es='es-2026-12-15',wcrc='wcrc-2026-12-15',gdc=None)
def one(c):
    b,h=conf(c); out=[]
    p=D+(dirs[c] or 'x')+'/measurement-lists.json'; ml=json.load(open(p)) if os.path.exists(p) else None
    for m in ('Flow','Stage','Rainfall'):
        try: r=ET.fromstring(requests.get(f'{b}{h}?Service=Hilltop&Request=SiteList&Measurement={m}',timeout=45).content)
        except Exception as e: out.append((c,m,'ERR',type(e).__name__)); continue
        ns=[s.get('Name') for s in r.iter('Site')]
        if ml is None: out.append((c,m,len(ns),'no stored lists')); continue
        miss=[n for n in ns if n in ml and not any((x['MeasurementName'] or '').lower()==m.lower() for x in ml[n] or [])]
        out.append((c,m,'sites',len(ns),'in store',sum(n in ml for n in ns),'row missing',len(miss),miss[:6]))
    return out
with cf.ThreadPoolExecutor(7) as p:
    for o in p.map(one,dirs): [print(*x) for x in o]
