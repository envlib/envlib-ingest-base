import numpy as np, pandas as pd
z=np.load('cache/data.ecan.govt.nz/stage/68806/p.npz'); s=pd.Series(z['v'],pd.DatetimeIndex(z['t'].astype('datetime64[us]'))); f=np.load('cache/data.ecan.govt.nz/flow/68806/p.npz'); q=pd.DataFrame({'t':pd.DatetimeIndex(f['t'].astype('datetime64[us]')),'v':f['v']}); q['k']=q.groupby('t').cumcount()
w=q.pivot(index='t',columns='k',values='v').join(s.rename('s')).dropna(subset=['s']); cut=pd.Timestamp('2026-11-04 23:45'); b=w[w.index<cut]; p=b.groupby((b.s/.02).round()*.02)[0].median(); print('curve',{round(k,2):round(v,2) for k,v in p.items()})
a=w[w.index>=cut].dropna(); e=np.interp(a.s,p.index,p.values); n=np.where((a[0]-e).abs()<(a[1]-e).abs(),a[0],a[1]); o=np.where(n==a[0],a[1],a[0]); d=pd.DataFrame({'stage':a.s,'in range':a.s.between(p.index.min(),p.index.max()),'near/curve':n/e,'far/curve':o/e,'row0/curve':a[0]/e,'row1/curve':a[1]/e},index=a.index)
g=d.resample('3D').median().round(3); g['rough near']=pd.Series(n,a.index).diff().abs().resample('3D').median().round(3); g['rough far']=pd.Series(o,a.index).diff().abs().resample('3D').median().round(3); print(g.to_string())
x=b.resample('7D').apply(lambda y:(y[0]/np.interp(y.s,p.index,p.values)).median() if len(y) else np.nan) if False else None
c=(b[0]/np.interp(b.s,p.index,p.values)).resample('7D').median().round(3); print('before, 7-day ratio to the curve',c.to_dict())
one=w[(w.index>=cut)&w[1].isna()]; print('single rows after the change',len(one))
