import os,sys; R=os.path.expanduser('~/git/envlib-repos/ingest/envlib-ingest-ecan-env'); sys.path[:0]=[R+'/raw',R]
import pandas as pd, numpy as np, config, source, itertools
def get(per):
    x=source._get_csv(config.WATER_DATA.format(ref='68806',period=per,stageflow='River%20Flow')); x['t']=pd.to_datetime(x.DateTime,format=config.DATETIME_FORMAT); x['k']=x.groupby('t').cumcount(); return x.pivot(index='t',columns='k',values='Value').dropna()
z=np.load('cache/data.ecan.govt.nz/stage/68806/p.npz'); s=pd.Series(z['v'],pd.DatetimeIndex(z['t'].astype('datetime64[us]'))+pd.Timedelta(hours=12)); f=np.load('cache/data.ecan.govt.nz/flow/68806/p.npz'); q=pd.DataFrame({'t':pd.DatetimeIndex(f['t'].astype('datetime64[us]'))+pd.Timedelta(hours=12),'v':f['v']}); b=q[q.t<'2026-11-05 11:45'].set_index('t').v
c=pd.concat([b,s],axis=1,keys=['q','s']).dropna(); p=c.groupby((c.s/.02).round()*.02).q.median()
W={}
for n,per in enumerate(('2_Days','2_Days','2_Days','1_Week','3_Months','3_Months')):
    w=get(per); W[f'{per}#{n}']=w; y=w.join(s.rename('s')).dropna(); e=np.interp(y.s,p.index,p.values); near0=((y[0]-e).abs()<(y[1]-e).abs()); print(per,n,'stamps',len(y),'row 0 nearer the old curve at',round(float(near0.mean()),3),'order changes',int((near0.values[1:]!=near0.values[:-1]).sum()))
for a,b in itertools.combinations(W,2):
    m=W[a].join(W[b],lsuffix='a',rsuffix='b').dropna(); same=((m['0a']==m['0b'])&(m['1a']==m['1b'])).mean(); print(a,'vs',b,len(m),'same order',round(float(same),3))
m=W['2_Days#0'].join(s.rename('s')).dropna(); e=np.interp(m.s,p.index,p.values); near=np.where((m[0]-e).abs()<(m[1]-e).abs(),m[0],m[1]); far=np.where(near==m[0],m[1],m[0]); print('by value: nearer series ratio',round(float(np.median(near/e)),4),'other',round(float(np.median(far/e)),4))
