import pandas as pd, numpy as np, json
H=pd.Timedelta(hours=1)
for t,e,step in (('flow1H','flow',1e-4),('stage1H','stage',1e-3),('rain1H','rain',.1)):
    T=pd.read_pickle(t+'.pkl'); E=pd.read_pickle(f'env_{e}.pkl').dropna(subset=['v']); E=E[E.time>='2026-12-14']; newest=E.time.max()
    S=json.load(open(t+'.stations.json')); act={s['ref']:s for s in S if s['time_range']['to_date']>'2026-12-22'}
    pts=E.groupby('station_ref').station_id.nunique(); print(f'== {t}: envlib refs with values {len(pts)}, refs with values at two points {list(pts[pts>1].index)}; tethys active {len(act)}; only envlib {sorted(set(pts.index)-set(act))}; only tethys {sorted(set(act)-set(pts.index))}')
    for lag in (-1,0,1):
        X=T.copy(); X['time']=X.time+lag*H; m=E[E.time<newest].merge(X[X.time<newest],left_on=['station_ref','time'],right_on=['ref','time'],suffixes=('_e','_t')); d=(m.v_e-m.v_t).abs()
        print(f'  tethys shifted {lag:+d} h: {len(m)} hours, equal {(d<=.5*step+1e-9+1e-5*m.v_e.abs()).mean():.4f}, within 1 % {(d<=.01*m.v_e.abs()+step).mean():.4f}, max diff {d.max():.4g}')
        if lag==0:
            b=m[d>.5*step+1e-9+1e-5*m.v_e.abs()]; print('   unequal by station (top)',b.groupby('ref').size().sort_values(ascending=False).head(6).to_dict(),'stations',b.ref.nunique(),'| median rel diff',float((b.v_e-b.v_t).abs().div(b.v_e.abs().clip(lower=step)).median()) if len(b) else 0)
    a=E[E.time<newest][['station_ref','time','v']].merge(T[T.time<newest][['ref','time','v']],left_on=['station_ref','time'],right_on=['ref','time'],how='outer',indicator=True); only=a[a._merge!='both']; print('  hours only envlib',(a._merge=='left_only').sum(),'only tethys',(a._merge=='right_only').sum(), only[only._merge=='right_only'].groupby('ref').size().sort_values(ascending=False).head(6).to_dict())
    n=[(r,s['station_id'],s['name'],E[E.station_ref==r].station_name.iloc[0]) for r,s in act.items() if r in pts.index and s['name']!=E[E.station_ref==r].station_name.iloc[0]]; print('  names differ at',len(n),n[:3])
