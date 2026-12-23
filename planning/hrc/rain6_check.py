"""HRC's Rain6 gauges through the toolkit: 14 days of every open gauge, the event share, max_gap, and two raw XML sums.
First run 2026-12-23 on scratch copies of hilltop-py and the toolkit that accept Rain6."""
import sys; sys.path.insert(0,'.')
import numpy as np, hilltoppy, envlib_ingest_base, collections, urllib.request, urllib.parse as up, xml.etree.ElementTree as ET, json, concurrent.futures as cf, inspect
from envlib_ingest_base import hilltop, resample
from envlib_ingest_base.intervals import event_share
assert tuple(map(int,hilltoppy.__version__.split('.')[:2]))>=(2,5), 'needs hilltop-py >= 2.5.0, which returns Rain6 (planning/hilltop-types/README.md)'
B='https://hilltopserver.horizons.govt.nz/'
C=json.load(open('census.json')); S,L=C['sites'],C['lists']
own=[n for n,v in L.items() for d in v if d['dt']=='Rain6' and any(q=='Rainfall' for q,_ in d['m']) and d['ts']=='StdSeries' and d['to']>='2026-11-23' and S[n].get('RecordingAuthority1')=='MWRC' and S[n].get('DataLicense')=='CC BY 4.0']
s=hilltop.HilltopSource(B,'data.hts')
a,b=np.datetime64('2026-12-08T00:00'),np.datetime64('2026-12-22T00:00')
def one(n):
    row=s.measurement(n,'Rainfall',variable='precipitation',statistic='sum'); t,v,q,nc=s.fetch(n,row,a,b); return n,t,v,q,nc
with cf.ThreadPoolExecutor(2) as p: R=list(p.map(one,own))
print('gauges fetched',len(R),'empty',[r[0] for r in R if r[1].size==0],'conflicts',sum(r[4] for r in R))
print('quality',collections.Counter(x for r in R for x in r[3].tolist()).most_common(6))
es=[(r[0],event_share(r[1],r[2])) for r in R if r[1].size]; print('event_share',collections.Counter(None if x is None else round(float(x if not isinstance(x,tuple) else x[0]),1) for _,x in es))
for mg in ('2h','3h','4h','6h'):
    hrs=wet=mm=0
    for n,t,v,q,nc in R:
        if not t.size: continue
        ht,hv=resample(t,v,statistic='sum',freq='1h',max_gap=mg,events=True); k=set(ht[np.isfinite(hv)].astype('datetime64[h]').tolist()); hrs+=len(k)
        lab=((t-np.timedelta64(1,'us')).astype('datetime64[h]')); w=collections.defaultdict(float)
        for l,x in zip(lab.tolist(),v.tolist()): w[l]+=x
        for l,x in w.items():
            if x>0 and l not in k: wet+=1; mm+=x
    print(mg,'hours stored',hrs,'of',len(R)*336,'wet hours absent',wet,round(mm,1),'mm')
for n in ['Makino at Halcombe Road','Mangahao at Kakariki']:
    r=[x for x in R if x[0]==n]
    if r:
        x=ET.fromstring(urllib.request.urlopen(B+'data.hts?Service=Hilltop&Request=GetData&Site='+up.quote(n)+'&Measurement=Rainfall&From=2026-12-08T12:00:00&To=2026-12-22T12:00:00',timeout=60).read())
        print(n,'toolkit',round(r[0][2].sum(),2),'raw xml',round(sum(float(e.findtext('I1')) for e in x.iter('E')),2))
        t,v=r[0][1],r[0][2]; i=np.flatnonzero(v>0)[0]; print([(str(t[k])[8:19],v[k]) for k in range(max(0,i-3),i+5)])
