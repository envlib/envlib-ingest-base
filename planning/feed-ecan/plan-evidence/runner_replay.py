"""The runner's own value path (runner.dataset_values) on ECan's saved readings, against what is live in envlib for the same hours."""
import sys, types, os, numpy as np, pandas as pd
from envlib_ingest_base import runner, hilltop
R=os.path.expanduser('~/git/envlib-repos/ingest/envlib-ingest-ecan-env'); sys.path[:0]=[R+'/raw',R]; import config as C
cache='assess/cache'; S='data.ecan.govt.nz'
def rec(name,ref):  # served order and repeats kept, as an adapter that does not dedupe would hand them on
    z=np.load(hilltop.site_dir(cache,S,name,ref)/'p.npz'); return z['t'].astype('datetime64[us]'),z['v']
for key,name,env,step in (('streamflow','Flow','flow',1e-4),('gage_height','Stage','stage',1e-3),('precipitation','Rainfall','rain',.1)):
    d=C.DATASETS[key]; enc=d['encoding']; stat=d['metadata']['aggregation_statistic']; cfg={'series':name,'metadata':d['metadata'],'stations':None}; refs=[p.name for p in (hilltop.site_dir(cache,S,name,'x').parent).iterdir() if p.is_dir()]
    conf=types.SimpleNamespace(SERIES={name:{'statistic':stat}},DATASETS={key:cfg},SLOTS={name:{r:3600 for r in refs}} if stat=='sum' else {},LEAD_HOURS=3)
    E=pd.read_pickle(f'env_{env}.pkl').dropna(subset=['v']); E=E[E.time>='2026-12-14 06:00']; got=[]
    for r in refs:
        t,v=rec(name,r); ok=(v>=enc['min_value'])&(v<=enc['max_value']); t,v=t[ok],v[ok]
        if name=='Rainfall' and t.size>1 and np.median(np.diff(np.sort(t[t>=np.datetime64('2026-12-14')])))>np.timedelta64(90,'m'): continue  # the cadence guard's rule
        x=runner.dataset_values(conf,cfg,r,t,v,np.full(t.size,np.nan),window_start=t.min() if t.size else None)
        if x is not None: got.append(pd.DataFrame({'ref':r,'time':pd.DatetimeIndex(x[0]).astype('datetime64[ns]'),'x':x[1]}))
    X=pd.concat(got); E['time']=E.time.astype('datetime64[ns]'); m=E.rename(columns={'station_ref':'ref'})[['ref','time','v']].merge(X[(X.time>='2026-12-14 06:00')&(X.time<=E.time.max())],on=['ref','time'],how='outer',indicator=True)
    b=m[m._merge=='both']; bad=b[(b.v-b.x).abs()>.5*step+1e-9+1e-6*b.v.abs()]; lo=m[m._merge=='left_only']; ro=m[m._merge=='right_only']
    print(f'== {key}: both {len(b)}, unequal {len(bad)} {bad.ref.value_counts().head(4).to_dict()} max {float((bad.v-bad.x).abs().max()) if len(bad) else 0:.4g}; live only {len(lo)} {lo.time.dt.strftime("%d %H").value_counts().head(3).to_dict()} {lo.ref.value_counts().head(3).to_dict()}; runner only {len(ro)} {ro.ref.value_counts().head(4).to_dict()}')
    if len(bad): print('   unequal span', bad.time.min(), 'to', bad.time.max(), 'sites', bad.ref.nunique(), '| per site', bad.groupby('ref').time.agg(['min','max','size']).drop_duplicates().astype(str).values.tolist()[:4])
    print('   runner only, by hour', ro.time.dt.strftime('%d %H').value_counts().head(5).to_dict(), '| live only at', {r: g.time.dt.strftime('%d %H').tolist()[:8] for r,g in lo.groupby('ref')})
