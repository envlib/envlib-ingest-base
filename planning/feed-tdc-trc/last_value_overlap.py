"""The `last_value` stations on each side (`profile.py`'s filter skipped these datasets): tethys's stations file
against envlib's 10-min flow collection. Read-only.

    uv run --no-project --with requests --with zstandard python last_value_overlap.py
"""
import io
import json

import requests
import zstandard

ACTIVE_FROM = '2026-12-07'
PAIRS = [('tasman-env', 'b8bc32b3146d39bcab767acb', '778dc6a945f6464951752a8f'),
         ('trc-env', '64c524b1293c9922693a8f8a', '74edfd56a26a95291253d7fc')]


def tget(bucket, key):
    r = requests.get(f'https://b2.tethys-ts.xyz/file/{bucket}/tethys/{key}', timeout=60)
    r.raise_for_status()
    return json.loads(zstandard.ZstdDecompressor().stream_reader(io.BytesIO(r.content)).read())


def main():
    for bucket, tid, coll in PAIRS:
        ts = {s['station_id']: s for s in tget(bucket, f'v4/{tid}/20220701T000000Z.stations.json.zst')}
        r = requests.get(f'https://api.envlib.xyz/collections/{coll}/locations', params={'f': 'GeoJSON'}, timeout=60)
        r.raise_for_status()
        el = {f['id'] for f in r.json()['features']}
        t_only = sorted(set(ts) - el)
        active = [ts[s]['name'] for s in t_only if ts[s]['time_range']['to_date'] >= ACTIVE_FROM]
        print(f'{bucket} last_value: tethys {len(ts)}, envlib {len(el)}, both {len(set(ts) & el)}, '
              f'tethys-only {len(t_only)} (active {len(active)}: {active}), envlib-only {len(el - set(ts))}')


if __name__ == '__main__':
    main()
