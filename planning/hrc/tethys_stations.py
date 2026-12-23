import json,requests,zstandard
base='https://b2.tethys-ts.xyz/file/hrc-env/tethys/'
z=lambda u: json.loads(zstandard.ZstdDecompressor().decompress(requests.get(base+u,timeout=60).content, max_output_size=2**28))
out={}
for d in z('v4.datasets.json.zst'):
    if d['frequency_interval']=='24H': continue
    v=z(f"v4/{d['dataset_id']}.versions.json.zst"); vd=v[-1]['version_date'].replace('-','').replace(':','').split('.')[0].rstrip('Z')+'Z'
    st=z(f"v4/{d['dataset_id']}/{vd}.stations.json.zst")
    act=[s for s in st if s['time_range']['to_date']>='2026-11-25']
    out[d['parameter']+'/'+d['product_code']]=[(s['ref'],s['station_id'],s['time_range']['from_date'][:10],s['time_range']['to_date'][:13]) for s in st]
    print(d['parameter'],d['product_code'],vd,'stations',len(st),'active',len(act))
    if d['parameter']=='precipitation': print(sorted(s['ref'] for s in act))
json.dump(out,open('tethys_stations.json','w'))
