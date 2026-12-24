import io, sys, requests, pandas as pd
API='https://api.envlib.xyz'
for n,c,p in (('flow','8110f89cb7001a784057654e','streamflow'),('stage','b7e14558d581cad74951fbfd','gage_height'),('rain','1afb8d0703aea65c3a912aeb','precipitation')):
    r=requests.get(f'{API}/collections/{c}/area',params={'coords':'POLYGON((165 -48,179.99 -48,179.99 -34,165 -34,165 -48))','datetime':'2026-12-14T00:00:00Z/..','f':'CSV','parameter-name':p},timeout=60); print(n,r.status_code,len(r.content))
    d=pd.read_csv(io.StringIO(r.text),dtype={'station_id':str,'station_ref':str,'station_name':str}); print(list(d.columns)); d['time']=pd.to_datetime(d['time'],utc=True).dt.tz_localize(None); d.rename(columns={p:'v'}).to_pickle('env_'+n+'.pkl'); print(d.time.max(),d.station_id.nunique())
    print(requests.get(f'{API}/collections/{c}').json()['envlib'])
