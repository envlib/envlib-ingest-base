# one week of raw ECan readings, flow and stage, 3 requests at a time (read-only); prints timing
import os, sys, time, concurrent.futures as cf, pickle
R=os.path.expanduser('~/git/envlib-repos/ingest/envlib-ingest-ecan-env'); sys.path[:0]=[R+'/raw',R]; sys.dont_write_bytecode=True
import config, source
n=sys.argv[1]; per=sys.argv[2]; cfg=config.DATASETS[n]; st=source.discover_stations(cfg); t0=time.time(); out={}; err=[]
def one(r):
    try: return r, source.fetch_site(cfg,r,per)
    except Exception as e: err.append((r,str(e)[:80])); return r,None
with cf.ThreadPoolExecutor(2) as ex:
    for r,d in ex.map(one,st): out[r]=d
pickle.dump((st,out),open(f'raw_{n}_{per}.pkl','wb')); print(n,len(st),'sites',sum(d is not None for d in out.values()),'with data',round(time.time()-t0),'s',err)
