import sys, json, warnings; warnings.filterwarnings('ignore')
from tethysts import Tethys
n,ds,par=sys.argv[1:4]
t=Tethys([{'bucket':'ecan-env-monitoring','public_url':'https://b2.tethys-ts.xyz/file','version':4}])
st=[s for s in t.get_stations(ds) if s['time_range']['to_date']>'2026-12-22']; ref={s['station_id']:s['ref'] for s in st}
r=t.get_results(ds,station_ids=list(ref),from_date='2026-12-14',squeeze_dims=True)
d=r[[par,'station_id']].to_dataframe().reset_index()[['station_id','time',par]].rename(columns={par:'v'}).dropna(); d['ref']=d.station_id.map(ref); d.to_pickle(n+'.pkl')
print(n,len(ref),'stations',len(d),'values to',d.time.max(),'| vars',sorted(r.variables),flush=True)
