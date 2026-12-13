"""Every dataset in tethys's gwrc-env bucket: owner, product, frequency, versions, stations, newest time."""
import io
import json
import sys

import requests
import zstandard

BASE = 'https://b2.tethys-ts.xyz/file/gwrc-env/tethys'


def get(key):
    r = requests.get(f'{BASE}/{key}', timeout=60)
    r.raise_for_status()
    return json.loads(zstandard.ZstdDecompressor().stream_reader(io.BytesIO(r.content)).read())


def main():
    dss = get('v4.datasets.json.zst')
    out = []
    for d in sorted(dss, key=lambda d: (d['owner'], d['parameter'], d['product_code'], str(d['frequency_interval']))):
        ds_id = d['dataset_id']
        vers = get(f'v4/{ds_id}.versions.json.zst')
        vds = [v['version_date'] for v in vers]
        row = {'id': ds_id, 'owner': d['owner'], 'feature': d['feature'], 'parameter': d['parameter'],
               'product': d['product_code'], 'freq': d['frequency_interval'], 'stat': d['aggregation_statistic'],
               'versions': vds, 'time_range': d.get('time_range'),
               'encoding': d.get('properties', {}).get('encoding', {}).get(d['parameter'])}
        out.append(row)
        print(json.dumps(row))
    json.dump(out, open(sys.argv[1], 'w'), indent=1)


if __name__ == '__main__':
    main()
