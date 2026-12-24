import pandas as pd, numpy as np
r=lambda f:pd.read_csv(f).assign(t=lambda x:pd.to_datetime(x.DateTime,format='%d/%m/%Y %I:%M:%S %p')); f=r('f3.csv'); s=r('s3.csv').drop_duplicates('t').set_index('t').Value; f['k']=f.groupby('t').cumcount(); w=f.pivot(index='t',columns='k',values='Value').join(s.rename('s')).dropna(subset=['s']); cut=pd.Timestamp('2026-11-05 11:45'); b=w[w.index<cut].dropna(subset=[0]); a=w[w.index>=cut].dropna(subset=[0,1]); one=w[(w.index>=cut)&w[1].isna()]
print('before: distinct flow per identical stage (4 dp): scatter',round(float((b[0]/b.groupby(b.s.round(3))[0].transform('median')-1).abs().quantile(.99)),5))
# grow the curve downward from the old one: A is the value nearest a smooth log-log fit, refitted on what it picks
x=lambda v:np.log(v-2.0); c=np.polyfit(x(b.s),np.log(b[0]),3)
for i in range(6):
    e=np.exp(np.polyval(c,x(a.s))); A=a[0].where((np.log(a[0]/e)).abs()<=(np.log(a[1]/e)).abs(),a[1]); c=np.polyfit(np.r_[x(b.s),x(a.s)],np.log(np.r_[b[0],A]),4)
e=np.exp(np.polyval(c,x(a.s))); B=a[1].where(A==a[0],a[0]); ra=np.log(A/e).abs(); rb=np.log(B/e).abs()
for lab,m in (('stage in the old range',a.s>=2.411),('stage below it',a.s<2.411),('last 2 days',a.index>a.index.max()-pd.Timedelta(days=2))): print(lab,int(m.sum()),'| A off its curve: median %.4f p99 %.4f | B: median %.4f | too close to call (both within 1 %%): %.3f'%(ra[m].median(),ra[m].quantile(.99),rb[m].median(),((ra[m]<.01)&(rb[m]<.01)).mean()))
t=pd.concat([b.assign(q=b[0]),a.assign(q=A)]).groupby(lambda i:0).apply(lambda y:0)
u=a.assign(q=A,o=B); g=u.groupby(u.s.round(4)); n=g.q.transform('size')>1; print('same stage, same A? spread p95 %.4f; B spread p95 %.4f'%(((u.q/g.q.transform('median')-1).abs()[n]).quantile(.95),((u.o/g.o.transform('median')-1).abs()[n]).quantile(.95)))
print('newest single values against A\'s curve:',[(str(i)[5:16],v,round(float(v/np.exp(np.polyval(c,x(st)))),3)) for i,v,st in zip(one.index[-6:],one[0][-6:],one.s[-6:])])
old=pd.read_csv('live68806.csv').assign(t=lambda q:pd.to_datetime(q.DateTime,format='%d/%m/%Y %I:%M:%S %p')); z=old[~old.t.duplicated(keep=False)].set_index('t').Value; j=z.to_frame('first').join(pd.concat([A.rename('A'),B.rename('B')],axis=1)).dropna(); print('stamps single at 02:35 UTC that now have two:',j.to_string())
print('average vs A: median %.3f, share of readings off by more than 10 %%: %.2f; mean ratio %.3f'%(((A+B)/2/A-1).abs().median(),(((A+B)/2/A-1).abs()>.1).mean(),((A+B)/2).mean()/A.mean()))
