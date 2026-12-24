import pandas as pd, json
T=pd.read_pickle('flow1H.pkl'); E=pd.read_pickle('env_flow.pkl').dropna(subset=['v'])
m=E[(E.station_ref=='68806')].merge(T[T.ref=='68806'],on='time',suffixes=('_e','_t')); print('68806',m.station_name.iloc[0],m[['time','v_e','v_t']].tail(4).values.tolist(),'ratio',(m.v_e/m.v_t).describe()[['mean','min','max']].to_dict())
R=pd.read_pickle('rain1H.pkl'); ER=pd.read_pickle('env_rain.pkl').dropna(subset=['v']); hi=ER.time.max()
for r in ('304610','228213','217810','315910','403601','227502','402001'):
    a=R[(R.ref==r)&(R.time<=hi)&(R.time>='2026-12-14')]; b=ER[(ER.station_ref==r)&(ER.time>='2026-12-14')]; o=a[~a.time.isin(b.time)]; print(r,'tethys hours',len(a),'envlib hours',len(b),'only tethys',len(o),'of those > 0 mm',int((o.v>0).sum()),'mm',round(float(o.v.sum()),1),'| envlib newest',b.time.max())
o=R[(R.time<=hi)].merge(ER[['station_ref','time']],left_on=['ref','time'],right_on=['station_ref','time'],how='left',indicator=True); o=o[o._merge=='left_only']; print('all only-tethys hours',len(o),'stations',o.ref.nunique(),'nonzero',int((o.v>0).sum()),'zero',int((o.v==0).sum()))
