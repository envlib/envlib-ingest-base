"""The HRC series cache_ranges.py showed as odd: percentiles, negative readings, extremes and daily medians over the 60-day raw cache,
and the spacing of Manawatu at Te Ao Nui's rain readings.

    python odd_series.py      (from envlib-ingest-hrc; output of 2026-12-24 in ~/data/hrc-gate-2026-12-24/odd_series.txt)
"""
import numpy as np
from envlib_ingest_base import hilltop, hilltop_council as hc
c=hc.load_config('config.py'); srv=hilltop.server_key(c.BASE_URL,c.HTS)
for m,sid,n in (('Flow','43','Mangahao at Kakariki'),('Stage','43',''),('Flow','1802','Pohangina at Piripiri'),('Stage','1802',''),('Flow','10969','Linton Drain'),('Stage','10969',''),('Stage','19495','Kaikokopu'),('Stage','10341','Kawhatau'),('Stage','14247','Makino at Floodgates'),('Flow','1808','Pohangina Saddle Rd')):
    t,v,q=hilltop.read_record(c.CACHE_DIR,srv,m,sid); d=t.astype('datetime64[D]')
    med=np.median(v); far=np.argsort(-abs(v-med))[:6]
    print(m,sid,n,'pct 1/50/99',np.round(np.percentile(v,[1,50,99]),3),'neg',int((v<0).sum()),'of',v.size,'codes',dict(zip(*[x.tolist() for x in np.unique(q,return_counts=True)])))
    print('   extremes',[(str(t[i])[:16],round(float(v[i]),2)) for i in sorted(far)])
    w=[(str(k)[5:],round(float(np.median(v[d==k])),2)) for k in np.unique(d)[::8]]; print('   daily medians',w)
t,v,q=hilltop.read_record(c.CACHE_DIR,srv,'Rainfall','19353'); print('19353',v.size,'zeros',int((v==0).sum()),[(str(a)[5:16],float(b)) for a,b in list(zip(t,v))[-25:]])
dt=np.diff(t).astype('timedelta64[m]').astype(int); print('gaps h pct',np.percentile(dt/60,[50,90,99,100]))
