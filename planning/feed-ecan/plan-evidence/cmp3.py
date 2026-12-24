import pickle, numpy as np, pandas as pd, envlib_ingest_base
from envlib_ingest_base import resample
print('toolkit',envlib_ingest_base.__version__)
for n,t,e,step in (('streamflow','flowLV','flow',1e-4),('gage_height','stageLV','stage',1e-3)):
    st,raw=pickle.load(open(f'raw_{n}_1_Week.pkl','rb')); T=pd.read_pickle(t+'.pkl'); E=pd.read_pickle(f'env_{e}.pkl').dropna(subset=['v']); hrs=pd.date_range('2026-12-17 12:00','2026-12-23 22:00',freq='h').astype('datetime64[ns]'); rows=[]; Q=[]
    for ref,d in raw.items():
        s=d.drop_duplicates('time').set_index('time')['value'].sort_index(); s.index=s.index.astype('datetime64[ns]').round('min'); s=s[~s.index.duplicated()]
        i=np.interp(hrs.values.astype('int64'),s.index.values.astype('int64'),s.values); x=T[T.ref==ref].copy(); x['time']=x.time.astype('datetime64[ns]'); rows.append(pd.DataFrame({'ref':ref,'t':x.set_index('time').v.reindex(hrs).values,'i':i}))
        a,b=resample(s.index.values.astype('datetime64[us]'),s.values,statistic='mean',freq='15min',gap_multiplier=3.0,min_coverage=.75,round_to='1min'); q=pd.Series(b,pd.DatetimeIndex(a).astype('datetime64[ns]')).dropna(); g=q.groupby(q.index.floor('h')); q=g.mean()[g.size()==4]
        y=E[E.station_ref==ref].copy(); y['time']=y.time.astype('datetime64[ns]'); m=pd.concat([q.rename('q'),y.set_index('time').v.rename('h')],axis=1).dropna(); m=m[(m.index>='2026-12-17 12:00')&(m.index<='2026-12-23 21:00')]; Q.append(m.assign(ref=ref))
    D=pd.concat(rows).dropna(); ok=(D.t-D.i).abs()<=.5*step+1e-9+1e-5*D.t.abs(); print(n,'last_value == reading interpolated to HH:00:',f'{ok.mean():.4f} of {len(D)}')
    Q=pd.concat(Q); d=(Q.q-Q.h).abs(); bad=d>1.01*step+1e-9; print('   hourly value vs the mean of its four 15-min values:',len(Q),'hours, differ',int(bad.sum()),'max',float(d.max()),Q[bad].ref.value_counts().head(4).to_dict())
    print('   envlib max',E.v.max(),E.loc[E.v.idxmax(),'station_name'])
