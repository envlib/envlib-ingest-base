"""HRC's feed row (planning/feed-orc/profile.py with HRC's row), read-only: each tethys bucket's datasets (versions, encoding, newest time), envlib's
datasets per owner, and per planned product the stations each side holds (tethys-only active ones stop updating).
Usage: python profile.py <out.json>"""
import io
import json
import sys

import requests
import zstandard

API = 'https://api.envlib.xyz'
TB = 'https://b2.tethys-ts.xyz/file'
ROWS = {'hrc': 'hrc-env'}
ACTIVE_FROM = '2026-12-09'  # tethys's HRC stopped on 2026-12-10


def tget(bucket, key):
    r = requests.get(f'{TB}/{bucket}/tethys/{key}', timeout=60)
    r.raise_for_status()
    return json.loads(zstandard.ZstdDecompressor().stream_reader(io.BytesIO(r.content)).read())


def catalogue(owner):
    r = requests.get(f'{API}/catalogue', params={'owner': owner, 'limit': 50}, timeout=60)
    r.raise_for_status()
    return r.json()['entries']


def main():
    report = {}
    for owner, bucket in ROWS.items():
        print(f'===== {owner} / {bucket}')
        dss = tget(bucket, 'v4.datasets.json.zst')
        tds = {}
        for d in sorted(dss, key=lambda d: (d['parameter'], d['product_code'], str(d['frequency_interval']))):
            vers = [v['version_date'] for v in tget(bucket, f'v4/{d["dataset_id"]}.versions.json.zst')]
            enc = d.get('properties', {}).get('encoding', {}).get(d['parameter'])
            tr = d.get('time_range') or {}
            tds[d['dataset_id']] = dict(d, _versions=vers)
            print(f'  {d["dataset_id"]} {d["owner"]:<28} {d["parameter"]:<14} {d["product_code"]:<12} '
                  f'{str(d["frequency_interval"]):<5} {d["aggregation_statistic"]:<12} versions={vers} '
                  f'to={tr.get("to_date")} enc={enc}')
        entries = catalogue(owner)
        print(f'  envlib: {len(entries)} datasets')
        env = {}
        for e in entries:
            m = e['metadata']
            env[(m['variable'], m['frequency_interval'])] = e['dataset_id']
            print(f'    {e["dataset_id"]} {m["variable"]} {m["frequency_interval"]} time_end {m["time_end"]}')
        # the planned pairs: each raw_data 1H and last_value tethys dataset of the council's own owner
        for tid, d in tds.items():
            if d['product_code'] not in ('raw_data', 'last_value') or d['frequency_interval'] not in ('1H', None):
                continue
            if d['product_code'] == 'last_value':
                cands = [k for k in env if k[0] == d['parameter'] and k[1] not in ('1h', 'day')]
            else:
                cands = [k for k in env if k == (d['parameter'], '1h')]
            if not cands:
                print(f'  -- tethys {tid} {d["parameter"]} {d["product_code"]}: NO envlib collection')
                continue
            coll = env[cands[0]]
            vd = d['_versions'][-1]
            vkey = vd[:10].replace('-', '') + 'T000000Z'
            tst = {s['station_id']: s for s in tget(bucket, f'v4/{tid}/{vkey}.stations.json.zst')}
            r = requests.get(f'{API}/collections/{coll}/locations', params={'f': 'GeoJSON'}, timeout=60)
            r.raise_for_status()
            el = {f['id']: f['properties'] for f in r.json()['features']}
            both = set(el) & set(tst)
            t_only = sorted(set(tst) - set(el))
            active = [s for s in t_only if (tst[s].get('time_range') or {}).get('to_date', '') >= ACTIVE_FROM]
            e_only = sorted(set(el) - set(tst))
            renamed = [(s, tst[s].get('name'), el[s].get('label')) for s in both if tst[s].get('name') != el[s].get('label')]
            print(f'  -- {d["parameter"]} {d["product_code"]} {cands[0]}: envlib {coll} {len(el)}, tethys {tid} '
                  f'{len(tst)} @ {vd}; both {len(both)}, tethys-only {len(t_only)} ({len(active)} active), '
                  f'envlib-only {len(e_only)}, name differs {len(renamed)}')
            for s in active:
                print(f'     stops: {s} ref={tst[s].get("ref")!r} {tst[s].get("name")!r}')
            for s in e_only:
                print(f'     new to tethys: {s} {el[s].get("station_ref")!r} {el[s].get("label")!r}')
            for n in renamed:
                print(f'     name: {n}')
            report[f'{owner} {tid}'] = {'collection': coll, 'tethys': tid, 'version': vd, 'both': sorted(both),
                                        'tethys_only': t_only, 'active_stop': active, 'envlib_only': e_only,
                                        'renamed': renamed}
    json.dump(report, open(sys.argv[1], 'w'), indent=1, default=str)


if __name__ == '__main__':
    main()
