import pickle, os, numpy as np, datetime as dt, collections
S=os.path.expanduser('~/data/ecan-feed-2026-12-24/side-by-side/'); C=os.path.expanduser('~/data/ecan-cache/data.ecan.govt.nz/rain/'); raw={}
def r(ref):
    if ref not in raw: z=np.load(C+ref+'/readings.npz'); raw[ref]=dict(zip(z['t'].astype('datetime64[us]').astype('datetime64[s]').tolist(),z['v']))
    return raw[ref]
T=collections.Counter(); W=collections.defaultdict(collections.Counter)
for d in ('02','07','12','17'):
    o,n=(pickle.load(open(f'{S}{x}_rain_{d}.pkl','rb')) for x in ('old','new'))
    first=np.datetime64(f'2026-12-{d}T05:39')+np.timedelta64(35,'h'); lo=(first-np.timedelta64(40,'h')).astype('datetime64[h]').astype('datetime64[s]').tolist()
    for k in set(o)|set(n):
        a,b=({t:x for t,x in s.get(k,{}).items() if t>=lo} for s in (o,n)); q=r(k[1])
        for t in set(a)|set(b):
            true=q.get(t+dt.timedelta(hours=1)); kind='both' if t in a and t in b else 'old only' if t in a else 'new only'
            T[kind]+=1; v=a.get(t,b.get(t)); W[kind+(' wet' if v>0 else ' dry')][k[1]]+=1
            for lab,s in (('old',a),('new',b)):
                if t in s and (true is None or abs(true-s[t])>.05): T[lab+' WRONG']+=1; W[lab+' WRONG'][k[1]]+=1
print(dict(T)); [print(k,sum(v.values()),v.most_common(5)) for k,v in W.items() if not k.startswith('both')]
