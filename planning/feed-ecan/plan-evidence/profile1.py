import io, json, collections, concurrent.futures as cf
import requests, zstandard
B='https://b2.tethys-ts.xyz/file/ecan-env-monitoring/tethys/'
def g(k): return json.loads(zstandard.ZstdDecompressor().stream_reader(io.BytesIO(requests.get(B+k,timeout=60).content)).read())
ds=g('v4.datasets.json.zst'); print('datasets',len(ds))
for d in sorted(ds,key=lambda d:str(d.get('modified_date')))[-14:]: print(d.get('modified_date'),d['dataset_id'],d['parameter'],d['product_code'],d['frequency_interval'],d['owner'],d['method'])
P={'flow1H':'8d4afa6c8e82d91b81879c12','flowLV':'cf27c7f69498bc0ad19f7423','stage1H':'4297b060aa49016530779246','stageLV':'64db056f26bf438b5e3d84d3','rain1H':'c3a09c8a5da175897916e8e8'}
for n,i in P.items():
    v=g(f'v4/{i}.versions.json.zst'); s=g(f'v4/{i}/20220331T000000Z.stations.json.zst'); c=g(f'v4/{i}/20220331T000000Z.results_chunks.json.zst')
    json.dump(s,open(n+'.stations.json','w')); json.dump(c,open(n+'.chunks.json','w'))
    refs=collections.defaultdict(list)
    for x in s: refs[x['ref']].append((x['station_id'],x['time_range']['to_date'][:10],x.get('name')))
    print(n,'versions',[x['version_date'] for x in v],'stations',len(s),'chunks/stn',collections.Counter(collections.Counter(x['station_id'] for x in c).values()),'chunk MB',round(sum(x['content_length'] for x in c)/1e6,1))
    print('   shared refs',{r:x for r,x in refs.items() if len(x)>1})
    print('   stale',[(x['ref'],x['time_range']['to_date'][:10]) for x in s if x['time_range']['to_date']<'2026-12-20'])
    print('   keys',sorted(s[0]),s[0].get('properties'), 'missing alt',sum(x.get('altitude') is None for x in s), 'nonnumeric ref',[x['ref'] for x in s if not x['ref'].isdigit()])
print({k:v for k,v in ds[0].items() if k!='extent'})
