"""The `last_value` stations on each side (`profile.py`'s filter skipped these datasets): tethys's stations file
against envlib's subhourly flow collection. Read-only.

    uv run --no-project --with requests --with zstandard python last_value_overlap.py
"""
import io
import json

import requests
import zstandard

ACTIVE_FROM = '2026-12-10'
# ORC (planning/feed-wcrc/last_value_overlap.py with ORC's pair): tethys orc-env's last_value, version 2022-05-01,
# against envlib's orc-streamflow-10min
PAIRS = [('orc-env', 'd8eb2030617181434372a51d', 'ac46f65a65a725e2d0050393')]
VERSION_KEY = '20220501T000000Z'


def tget(bucket, key):
    r = requests.get(f'https://b2.tethys-ts.xyz/file/{bucket}/tethys/{key}', timeout=60)
    r.raise_for_status()
    return json.loads(zstandard.ZstdDecompressor().stream_reader(io.BytesIO(r.content)).read())


def main():
    for bucket, tid, coll in PAIRS:
        ts = {s['station_id']: s for s in tget(bucket, f'v4/{tid}/{VERSION_KEY}.stations.json.zst')}
        r = requests.get(f'https://api.envlib.xyz/collections/{coll}/locations', params={'f': 'GeoJSON'}, timeout=60)
        r.raise_for_status()
        el = {f['id'] for f in r.json()['features']}
        t_only = sorted(set(ts) - el)
        active = [ts[s]['name'] for s in t_only if ts[s]['time_range']['to_date'] >= ACTIVE_FROM]
        print(f'{bucket} last_value: tethys {len(ts)}, envlib {len(el)}, both {len(set(ts) & el)}, '
              f'tethys-only {len(t_only)} (active {len(active)}: {active}), envlib-only {len(el - set(ts))}')


if __name__ == '__main__':
    main()
