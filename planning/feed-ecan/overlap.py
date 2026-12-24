"""ECan's tethys products against envlib's datasets, read-only: the stations on each side, by station_id, and the last two days' values.

    uv run --no-project --with requests --with zstandard python overlap.py
"""
import io, json
import requests, zstandard

TB = 'https://b2.tethys-ts.xyz/file/ecan-env-monitoring/tethys/v4'; API = 'https://api.envlib.xyz'; ACTIVE = '2026-12-20'
PAIRS = [('streamflow 1H', '8d4afa6c8e82d91b81879c12', '8110f89cb7001a784057654e'), ('streamflow last_value', 'cf27c7f69498bc0ad19f7423', '8110f89cb7001a784057654e'),
         ('gage_height 1H', '4297b060aa49016530779246', 'b7e14558d581cad74951fbfd'), ('gage_height last_value', '64db056f26bf438b5e3d84d3', 'b7e14558d581cad74951fbfd'),
         ('precipitation 1H', 'c3a09c8a5da175897916e8e8', '1afb8d0703aea65c3a912aeb')]
get = lambda k: json.loads(zstandard.ZstdDecompressor().stream_reader(io.BytesIO(requests.get(f'{TB}/{k}', timeout=60).content)).read())
for name, tid, coll in PAIRS:
    ts = {s['station_id']: s for s in get(f'{tid}/20220331T000000Z.stations.json.zst')}
    loc = requests.get(f'{API}/collections/{coll}/locations', params={'f': 'GeoJSON'}, timeout=60).json()['features']; el = {f['id']: f['properties'] for f in loc}
    act = {s for s in ts if ts[s]['time_range']['to_date'] >= ACTIVE}; refs = {}
    for i, p in el.items(): refs.setdefault(p.get('station_ref'), []).append(i)
    stop = sorted(act - set(el)); nm = {v['label']: k for k, v in el.items()}
    print(f'{name}: tethys {len(ts)} ({len(act)} active), envlib {len(el)}; active in both {len(act & set(el))}; active only in tethys {len(stop)}; only in envlib {len(set(el) - set(ts))}')
    for s in stop[:12]: print('    stops:', s, ts[s]['ref'], ts[s].get('name'), '| same name in envlib:', nm.get(ts[s].get('name')))
    print('    envlib refs with two points:', {r: len(i) for r, i in refs.items() if len(i) > 1})

# the active tethys stations envlib holds under another station_id: matched by ECan's site number (tethys `ref`, envlib `station_ref`)
import math
print('\nmatched by site number:')
for name, tid, coll in PAIRS:
    ts = {s['station_id']: s for s in get(f'{tid}/20220331T000000Z.stations.json.zst')}
    loc = requests.get(f'{API}/collections/{coll}/locations', params={'f': 'GeoJSON'}, timeout=60).json()['features']; ids = {f['id'] for f in loc}; by = {}
    for f in loc: by.setdefault(f['properties'].get('station_ref'), []).append(f)
    d, none, two = [], [], 0
    for s in ts.values():
        if s['time_range']['to_date'] < ACTIVE or s['station_id'] in ids: continue
        m = by.get(s['ref'])
        if not m: none.append((s['ref'], s.get('name'))); continue
        two += len(m) > 1; x, y = s['geometry']['coordinates'][:2]
        d.append((round(min(math.hypot((f['geometry']['coordinates'][0] - x) * 81000, (f['geometry']['coordinates'][1] - y) * 111000) for f in m)), s['ref'], s.get('name')))
    d.sort(); print(f'  {name}: {len(d)} matched, metres apart {[x[0] for x in d]}; the furthest {d[-3:]}; two envlib points {two}; no envlib station {none}')
