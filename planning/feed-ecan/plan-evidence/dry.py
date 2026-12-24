# a dry version of the station rule the plan proposes, on the real station lists: every envlib point -> the tethys station it would write to
import json, pandas as pd, math
for t,e in (('flow1H','flow'),('flowLV','flow'),('stage1H','stage'),('stageLV','stage'),('rain1H','rain')):
    S=json.load(open(t+'.stations.json')); E=pd.read_pickle(f'env_{e}.pkl'); has=set(E.dropna(subset=['v']).station_id); P=E.drop_duplicates('station_id'); live={}
    for s in sorted(S,key=lambda s:s['time_range']['to_date']): live[s['ref']]=s
    act={s['station_id'] for s in S if s['time_range']['to_date']>'2026-12-22'}; same=moved=new=0; got=[]; far=[]
    for r in P.itertuples():
        if r.station_id not in has: continue
        o=live.get(r.station_ref)
        if o is None: new+=1; continue
        got.append(o['station_id']); x,y=o['geometry']['coordinates']; m=math.hypot((x-r.lon)*math.cos(math.radians(r.lat)),y-r.lat)*111195
        if o['station_id']==r.station_id: same+=1
        else: moved+=1; far.append(round(m))
    ids={s['station_id'] for s in S}; clash=[r.station_ref for r in P.itertuples() if r.station_id in has and r.station_ref not in live and r.station_id in ids]
    print(t,'points with values',same+moved+new,'| own id',same,'| tethys id kept',moved,'(max m',max(far),') | new',new,'| two points to one id',len(got)-len(set(got)),'| active tethys stations not written',len(act-set(got)),'| written but not active',len(set(got)-act),'| id taken by another ref',clash)
