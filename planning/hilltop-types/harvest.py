"""Raw MeasurementList XML at every configured measurement's sites, the seven live councils. Read-only, one request at a
time per server, resumable. Council stop: 5 failures in a row or the time budget."""
import concurrent.futures as cf,hashlib,importlib.util,json,pathlib,sys,time,urllib.parse as up,xml.etree.ElementTree as ET,requests
R=pathlib.Path.home()/'git/envlib-repos/ingest'; BUDGET=float(sys.argv[1]); only=sys.argv[2:]
def conf(c):
    t=(R/f'envlib-ingest-{c}/config.py').read_text(); import re
    b=re.search(r"^BASE_URL = '([^']+)'",t,re.M).group(1)+re.search(r"^HTS = '([^']+)'",t,re.M).group(1)
    return b
NAMES=dict(gdc=['Flow','Water Level','Rainfall'],mdc=['Flow','Stage','Rainfall'],gwrc=['Flow','Stage','Rainfall'],tdc=['Flow','Stage','Rainfall'],trc=['Flow','Stage','Rainfall'],es=['Flow','Water Level','Rainfall'],
 wcrc=['Flow (bubbler 1)','Flow (radar)','Flow (encoder)','Flow (bubbler 2)','Flow','Stage (bubbler 1)','Stage (radar)','Stage (encoder)','Stage (bubbler 2)','Stage','Rainfall (raw)'])
def one(c):
    t0=time.time(); d=pathlib.Path(c); d.mkdir(exist_ok=True); b=conf(c); lf=d/'sites.json'
    sites=json.loads(lf.read_text()) if lf.exists() else None
    if sites is None:
        sites={}
        for m in NAMES[c]:
            r=requests.get(f'{b}?Service=Hilltop&Request=SiteList&Measurement={up.quote(m)}',timeout=90)
            for s in ET.fromstring(r.content).iter('Site'): sites.setdefault(s.get('Name'),[]).append(m)
        lf.write_text(json.dumps(sites,ensure_ascii=False))
    n=err=run=0
    for s in sites:
        f=d/(hashlib.sha1(s.encode()).hexdigest()[:16]+'.xml')
        if f.exists(): continue
        if time.time()-t0>BUDGET: break
        try:
            r=requests.get(f'{b}?Service=Hilltop&Request=MeasurementList&Site={up.quote(s)}',timeout=60); r.raise_for_status(); ET.fromstring(r.content); f.write_bytes(r.content); n+=1; run=0
        except Exception as e:
            err+=1; run+=1
            if run>=5: break
    return c,len(sites),'have',len(list(d.glob('*.xml'))),'new',n,'err',err,round(time.time()-t0)
cs=only or list(NAMES)
with cf.ThreadPoolExecutor(7) as p:
    for r in p.map(one,cs): print(*r,flush=True)
