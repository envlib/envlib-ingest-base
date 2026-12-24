import numpy as np, pandas as pd, glob, os
C='assess/cache/data.ecan.govt.nz/'
def L(k,r): 
    z=np.load(f'{C}{k}/{r}/p.npz'); return pd.DataFrame({'t':pd.DatetimeIndex(z['t'].astype('datetime64[us]')).astype('datetime64[ns]'),'v':z['v']})
q=L('flow','68806'); s=L('stage','68806').set_index('t').v; q['k']=q.groupby('t').cumcount(); w=q.pivot(index='t',columns='k',values='v').join(s.rename('s')).dropna(subset=['s']); cut=pd.Timestamp('2026-11-04 23:45'); b=w[w.index<cut]
p=b.groupby(b.s.round(2))[0].median(); a=w[w.index>=cut].dropna(); e=pd.Series(np.interp(a.s,p.index,p.values),a.index); A=a[0].where((a[0]-e).abs()<=(a[1]-e).abs(),a[1]); B=a[1].where(A==a[0],a[0])
rng=a.s>=p.index.min(); print('stage range before the change',b.s.min().round(3),b.s.max().round(3),'| readings after, inside that range',int(rng.sum()),'of',len(a))
print('raw readings around the change (UTC, stage, value 1, value 2):'); print(w.loc[cut-pd.Timedelta('15min'):cut+pd.Timedelta('20min'),['s',0,1]].round(3).to_string())
E=pd.read_pickle('env_flow.pkl').dropna(subset=['v']); E=E[E.station_ref=='68806'].set_index('time').v; T=pd.read_pickle('flow1H.pkl'); T=T[T.ref=='68806'].set_index('time').v
d=pd.DataFrame({'stage m':a.s,'curve':e,'A':A,'B':B,'avg':(A+B)/2}).resample('D').mean(); d=d.join(E.resample('D').mean().rename('envlib')).join(T.resample('D').mean().rename('tethys')); print(d.loc[['2026-11-06','2026-11-12','2026-11-18','2026-11-24','2026-12-02','2026-12-11','2026-12-12','2026-12-15','2026-12-18','2026-12-20','2026-12-22','2026-12-23']].round(2).to_string())
r=(A+B)/2/A-1; print('envlib average against A inside range: median %.3f p95 %.3f max %.3f'%(r[rng].median(),r[rng].abs().quantile(.95),r[rng].abs().max()))
S=pd.read_pickle('summary_water.pkl'); x=S[S.site_no==68806].iloc[0]; print('ECan site list:',x['Last Sample'],'flow',x['Flow'],'stage',x['Stage Height'],'peak7',x['Peak 7Day Flow'],x['Peak Stage Time'])
u=pd.to_datetime(x['Last Sample'],format='%d/%m/%Y %I:%M:%S %p')-pd.Timedelta(hours=12); print('   service values then',w.loc[u-pd.Timedelta('10min'):u].round(3).to_string())
best=[]
for f in glob.glob(C+'flow/*/p.npz'):
    r_=f.split('/')[-2]
    if r_=='68806': continue
    o=L('flow',r_).drop_duplicates('t').set_index('t').v.reindex(B.index); best.append((float((o==B.round(3)).mean()),float(np.log(o.clip(lower=1e-3)).corr(np.log(B))),r_))
print('any other site serving B exactly:',sorted(best)[-2:],'best correlation',sorted((y,z) for _,y,z in best)[-3:])
for n in (1,3,6,12): m=s.rolling(f'{5*n}min').mean().reindex(B.index); g=B.groupby(m.round(3)).transform('median'); print('B against stage averaged over',5*n,'min: scatter',round(float((B/g-1).abs().median()),4))
for h in range(-3,4): print('B vs A shifted',h,'h corr',round(float(np.log(B).corr(np.log(A.shift(freq=f'{h}h').reindex(B.index)))),4),end=' | ')
