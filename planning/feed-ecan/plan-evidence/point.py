import pickle, numpy as np, pandas as pd
from envlib_ingest_base import resample
ns=lambda x: pd.DatetimeIndex(x).astype('datetime64[ns]')
for n,t,step in (('streamflow','flowLV',1e-4),('gage_height','stageLV',1e-3)):
    st,raw=pickle.load(open(f'raw_{n}_1_Week.pkl','rb')); T=pd.read_pickle(t+'.pkl'); T['time']=T.time.astype('datetime64[ns]'); hrs=pd.date_range('2026-12-17 12:00','2026-12-23 22:00',freq='h').astype('datetime64[ns]'); new=pd.Timestamp('2026-12-24 00:00'); R={}; have={}
    for ref,d in raw.items():
        d=d.assign(m=pd.to_datetime(d.time).dt.round('min')); d=d[~d.m.duplicated(keep=False)|(d.groupby('m')['value'].transform('nunique')==1)].drop_duplicates('m')
        for lab,f,s in (('15min point','15min','point'),('5min point','5min','point'),('15min mean','15min','mean'),('10min mean','10min','mean'),('5min mean','5min','mean')):
            a,b=resample(d.time.to_numpy(),d['value'].to_numpy(),statistic=s,freq=f,gap_multiplier=3.0,min_coverage=.75,round_to='1min'); x=pd.Series(b,ns(a)).dropna(); have[lab]=have.get(lab,0)+(new in x.index)
            y=T[T.ref==ref].set_index('time').v.reindex(hrs).dropna(); R.setdefault(lab,[]).append(pd.DataFrame({'t':y,'x':x.reindex(y.index),'ref':ref}))
    print('==',n,len(raw),'sites; hold the 00:00 value at the 00:42 pull:',have)
    for lab,r in R.items():
        r=pd.concat(r); m=r.dropna(); m=m[m.ref!='68806']; e=(m.x-m.t).abs(); print(f'  {lab}: {len(r)} tethys hours, missing {int(r.x.isna().sum())}; equal {(e<=.5*step+1e-9+1e-5*m.t.abs()).mean():.4f}; p95 {e.quantile(.95):.4g} p99 {e.quantile(.99):.4g} max {e.max():.4g}', r[r.x.isna()].ref.value_counts().head(3).to_dict())
