# the same raw week through resample under one toolkit version: a digest per dataset
import sys, pickle, hashlib, numpy as np, envlib_ingest_base as k, importlib.metadata as im
out={}
for n in ('streamflow','gage_height'):
    st,raw=pickle.load(open(f'raw_{n}_1_Week.pkl','rb'))
    for f in ('1h','15min'):
        for ref,d in raw.items():
            a,b=k.resample(d.time.to_numpy(),d['value'].to_numpy(),statistic='mean',freq=f,gap_multiplier=3.0,min_coverage=.75,round_to='1min'); out[n,f,ref]=(np.asarray(a).astype('datetime64[us]').astype('int64'),b)
pickle.dump(out,open(sys.argv[1],'wb')); print(k.__version__,{p:im.version(p) for p in ('envlib','cfdb','ebooklet','s3func')},len(out))
