"""List the datasets in tethys buckets, with each one's newest date: `python tethys_cat.py tasman-env trc-env`."""

import json, sys, requests, zstandard
base = 'https://b2.tethys-ts.xyz/file'
for b in sys.argv[1:]:
    r = requests.get(f'{base}/{b}/tethys/v4.datasets.json.zst', timeout=60); r.raise_for_status(); raw = r.content
    ds = json.loads(zstandard.ZstdDecompressor().decompress(raw))
    print('==', b, len(ds))
    for d in ds:
        tr = d.get('time_range') or {}
        print(f"  {d['dataset_id']} {d['parameter']:<14} {d['product_code']:<12} {str(d['frequency_interval']):<5} {d['owner'][:30]:<30} to {tr.get('to_date')}")
