"""Which DataType / TSType / Interpolation values each live council's server sends, against hilltop-py 2.4.1's fixed lists.
Up to N sites per configured measurement name, one request at a time per server."""
import collections,importlib.util,json,os,re,sys,time,urllib.parse as up,xml.etree.ElementTree as ET,concurrent.futures as cf,requests
from hilltoppy import utils
known={k:{x.value for x in getattr(utils,k)} for k in('DataType','TSType','Interpolation')}
R=os.path.expanduser('~/git/envlib-repos/ingest/envlib-ingest-')
def one(c):
    t=open(R+c+'/config.py').read(); b=re.search(r"^BASE_URL = '([^']+)'",t,re.M).group(1)+re.search(r"^HTS = '([^']+)'",t,re.M).group(1)
    s=t[t.index('\nSERIES'):]; s=s[:s.index('\n}')]
    names=sorted(set(re.findall(r"'((?:Flow|Stage|Rainfall|Water Level)[^']*)'",s)))
    t0=time.time(); q=lambda x: ET.fromstring(requests.get(f'{b}?Service=Hilltop&Request={x}',timeout=40).content)
    lists={}; 
    for m in names:
        try: lists[m]=[x.get('Name') for x in q('SiteList&Measurement='+up.quote(m)).iter('Site')]
        except Exception as e: lists[m]=[]
    sites=[]; 
    for m,l in lists.items(): sites+= l[::max(1,len(l)//60)]
    seen=collections.defaultdict(collections.Counter); hit=collections.Counter(); n=err=0
    for site in dict.fromkeys(sites):
        if time.time()-t0>70: break
        try: r=q('MeasurementList&Site='+up.quote(site))
        except Exception: err+=1; continue
        n+=1
        for d in r.iter('DataSource'):
            bad=False
            for k in known:
                v=d.findtext(k)
                if v and v not in known[k]: seen[k][v]+=1; bad=True
            if bad:
                for m in d.iter('Measurement'):
                    if (m.findtext('RequestAs') or '') in names: hit[m.findtext('RequestAs'),d.findtext('DataType')]+=1
    return c,names,{m:len(l) for m,l in lists.items()},n,err,{k:dict(v) for k,v in seen.items()},dict(hit)
print('known',known)
with cf.ThreadPoolExecutor(7) as p:
    for r in p.map(one,('gdc','mdc','gwrc','tdc','trc','es','wcrc')): print(r[0],r[2],'| sites read',r[3],'errors',r[4],'| unknown:',r[5],'| our measurements hit:',r[6])
C=json.load(open('census.json'))['lists']; print('hrc unknown',{k:collections.Counter(d[a] for v in C.values() for d in v if d[a] and d[a] not in known[k]) for k,a in(('DataType','dt'),('TSType','ts'),('Interpolation','ip'))})
