"""For each planned feed product (envlib collection -> tethys dataset in gwrc-env): the stations each side holds.

Reports, per product: stations in both, tethys-only (they stop updating), envlib-only (the feed would add them to
tethys), ref/name differences on shared stations, and whether each forecast input station is fed.
Reads the public envlib API (a few requests) and tethys's public bucket.
"""
import io
import json
import sys

import requests
import zstandard

API = 'https://api.envlib.xyz'
TETHYS = 'https://b2.tethys-ts.xyz/file/gwrc-env/tethys'

PRODUCTS = {
    # (envlib variable, envlib frequency) -> tethys dataset id; the envlib collection (dataset_id) is resolved from
    # the catalogue
    'gwrc': ('2022-06-21', [
        (('streamflow', '1h'), 'ee7644458ed666c7d2937115', 'streamflow 1H'),
        (('gage_height', '1h'), 'c15e34b7978c20c622aef4e4', 'gage_height 1H'),
        (('precipitation', '1h'), '7320bc2a0ce4b9fc06e15ee6', 'precipitation 1H'),
        (('streamflow', '15min'), 'd6ea22cb7b8e77341026d25b', 'streamflow last_value'),
    ]),
    'mdc': ('2023-03-20', [
        (('streamflow', '1h'), 'c77ffc2da729b54c1b7bdea5', 'streamflow 1H'),
        (('gage_height', '1h'), 'a92de36a1f8d5ab38ae33db2', 'gage_height 1H'),
        (('precipitation', '1h'), '3d2b6e62081632920679dbaf', 'precipitation 1H'),
        (('streamflow', '10min'), 'fa9d1b5601797f042f19e8c6', 'streamflow last_value'),
    ]),
}
# forecast inputs (forecasts-repos/*/model/parameters.yml): rain at the forecast station ids, flow and stage at
# predict_stations
FORECASTS = {
    'hutt': {'precipitation 1H': ['184857068f1ebbfd90c8d37a', '6453e61b618d3bc7b074f17a',
                                  'e808438b297e2e3f9052d700', '7e8f00a76d8b62902488c8a0'],
             'streamflow 1H': ['51fe7620f57b093ed8299c00'], 'gage_height 1H': ['51fe7620f57b093ed8299c00']},
    'mdc': {'precipitation 1H': ['61db272570e166386a821407', '01c17960687a274479981ecc', '42f0b4218bf7fe077361ca19'],
            'streamflow 1H': ['0bdf99671ede6bb530ad3a18'], 'gage_height 1H': ['0bdf99671ede6bb530ad3a18']},
}


def tethys_get(key):
    r = requests.get(f'{TETHYS}/{key}', timeout=60)
    r.raise_for_status()
    return json.loads(zstandard.ZstdDecompressor().stream_reader(io.BytesIO(r.content)).read())


def catalogue(owner):
    r = requests.get(f'{API}/catalogue', params={'owner': owner, 'limit': 50}, timeout=60)
    r.raise_for_status()
    return r.json()['entries']


def main():
    report = {}
    for council, (vd, prods) in PRODUCTS.items():
        entries = catalogue(council)
        print(f'===== {council}: {len(entries)} envlib datasets')
        for e in entries:
            m = e['metadata']
            print(f'  {e["dataset_id"]} {m["variable"]} {m["frequency_interval"]} time_end {m["time_end"]} '
                  f'modified_at {m["modified_at"]}')
        hourly = {(e['metadata']['variable'], e['metadata']['frequency_interval']): e['dataset_id'] for e in entries}
        vkey = vd.replace('-', '') + 'T000000Z'
        for vf, ds_id, label in prods:
            coll = hourly[vf]
            r = requests.get(f'{API}/collections/{coll}/locations', params={'f': 'GeoJSON'}, timeout=60)
            r.raise_for_status()
            locs = r.json()
            env = {f['id']: f['properties'] for f in locs['features']}
            tst = {s['station_id']: s for s in tethys_get(f'v4/{ds_id}/{vkey}.stations.json.zst')}
            both = sorted(set(env) & set(tst))
            t_only = sorted(set(tst) - set(env))
            e_only = sorted(set(env) - set(tst))
            names = [(sid, tst[sid].get('ref'), tst[sid].get('name'), env[sid].get('station_ref'),
                      env[sid]['label']) for sid in both]  # the API gives the station name as `label`
            renamed = [n for n in names if n[2] != n[4]]
            print(f'--- {council} {label}: envlib {coll} {len(env)} stations, tethys {ds_id} {len(tst)}; '
                  f'both {len(both)}, tethys-only {len(t_only)}, envlib-only {len(e_only)}, name differs {len(renamed)}')
            for sid in t_only:
                s = tst[sid]
                print(f'    tethys-only {sid} ref={s.get("ref")!r} name={s.get("name")!r} '
                      f'to={s.get("time_range", {}).get("to_date")}')
            for sid in e_only:
                print(f'    envlib-only {sid} {env[sid]}')
            for n in renamed:
                print(f'    name {n}')
            fc = FORECASTS['hutt' if council == 'gwrc' else 'mdc'].get(label, [])
            for sid in fc:
                where = 'fed' if sid in env else 'NOT IN ENVLIB'
                tname = tst.get(sid, {}).get('name')
                tto = tst.get(sid, {}).get('time_range', {}).get('to_date')
                print(f'    forecast input {sid} ({tname}, tethys to {tto}): {where}')
            report[f'{council} {label}'] = {'collection': coll, 'tethys': ds_id, 'envlib': env,
                                            'tethys_stations': tst, 'tethys_only': t_only, 'envlib_only': e_only}
    json.dump(report, open(sys.argv[1], 'w'), indent=1, default=str)


if __name__ == '__main__':
    main()
