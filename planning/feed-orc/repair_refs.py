"""Give ORC's stations in tethys their site numbers back (OPEN_WORK "Give ORC's stations in tethys their site numbers back").

ORC's cutover (2026-12-22) replaced each station's `ref` (`EM287`) with its name. This rewrites `ref`, and nothing else, in the three stations files.
The feed's next run then writes the numbers into the data chunks, once ORC's row has `match_ref: true`. Run from tethys-extraction-envlib:

    uv run python ~/git/envlib-repos/ingest/envlib-ingest-base/planning/feed-orc/repair_refs.py            # shows what would change
    uv run python ~/git/envlib-repos/ingest/envlib-ingest-base/planning/feed-orc/repair_refs.py --write    # writes it

The numbers come from envlib (`station_ref`, by station id) and must equal the ones the old extraction had written, as saved on 2026-12-21 for flow 1H and rain.
Each file is saved beside its new version before it is written, and read back after. Refused from :40 to :05, when ORC's feed (:50) may run. Safe to run again.
"""

import argparse
import datetime
import json
import pathlib
import sys

import boto3
import requests
import yaml
import zstandard

BUCKET, VERSION = 'orc-env', '20220501T000000Z'
PAIRS = {'85316aa3edfc6ee9cf517644': 'de9d50540eaa20e0cfcc5626', 'd8eb2030617181434372a51d': 'ac46f65a65a725e2d0050393',
         'f000f88185bd8c0711736973': 'c94cb87c7a72cab23d7c178e'}  # tethys dataset: envlib collection  # fmt: skip
ORIGINALS = pathlib.Path('~/data/orc-gate-2026-12-21/tethys').expanduser()
OUT = pathlib.Path('~/data/orc-ref-repair').expanduser()


def repaired(stations, numbers, originals):
    """The stations with `ref` set to the site number. Raises unless every ref is now the name or already the number."""
    out = []
    for s in stations:
        sid, number = s['station_id'], numbers.get(s['station_id'])
        if not number:
            raise ValueError(f'{sid} ({s["name"]}): envlib has no site number')
        if originals.get(sid, number) != number:
            raise ValueError(f'{sid} ({s["name"]}): envlib says {number}, tethys had {originals[sid]}')
        if s['ref'] not in (s['name'], number):
            raise ValueError(f'{sid} ({s["name"]}): ref {s["ref"]!r} is neither its name nor {number}')
        out.append({**s, 'ref': number})
    if len({s['ref'] for s in out}) != len(out):
        raise ValueError('two stations would share a number')
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--secret', default='~/tethys-feed-secrets/tethys_feed_orc.yml')
    ap.add_argument('--api', default='https://api.envlib.xyz')
    a = ap.parse_args()
    cc = yaml.safe_load(pathlib.Path(a.secret).expanduser().read_text())['connection_config']
    now = datetime.datetime.now(datetime.timezone.utc)
    if a.write and '127.0.0.1' not in cc['endpoint_url'] and not 5 <= now.minute < 40:
        sys.exit(f'REFUSED at :{now.minute:02d}: ORC\'s feed may be running; write between :05 and :40')
    s3 = boto3.client(cc['service_name'], endpoint_url=cc['endpoint_url'], aws_access_key_id=cc['aws_access_key_id'],
                      aws_secret_access_key=cc['aws_secret_access_key'])  # fmt: skip
    originals = {s['station_id']: s['ref'] for f in ORIGINALS.glob('*.stations.json') for s in json.loads(f.read_text())}
    todo = []
    for ds, coll in PAIRS.items():  # all three are read and checked before anything is written
        r = requests.get(f'{a.api}/collections/{coll}/locations', params={'f': 'GeoJSON'}, timeout=60)
        r.raise_for_status()
        numbers = {f['id']: f['properties']['station_ref'] for f in r.json()['features']}
        key = f'tethys/v4/{ds}/{VERSION}.stations.json.zst'
        o = s3.get_object(Bucket=BUCKET, Key=key)
        body = o['Body'].read()
        old = json.loads(zstandard.ZstdDecompressor().decompressobj().decompress(body))
        new = repaired(old, numbers, originals)
        n = sum(x != y for x, y in zip(old, new))
        print(f'{ds}: {len(old)} stations, {n} refs to change, {sum(s["station_id"] in originals for s in old)} checked against the originals; '
              f'e.g. {old[0]["ref"]!r} -> {new[0]["ref"]!r}')  # fmt: skip
        todo.append((ds, key, o, body, new, n))
    if not a.write:
        print('nothing written (add --write)')
        return
    OUT.mkdir(parents=True, exist_ok=True)
    for ds, key, o, body, new, n in todo:
        if not n:
            continue
        stamp = f'{ds}-{now:%Y%m%dT%H%M%S}'
        (OUT / f'{stamp}-before.stations.json.zst').write_bytes(body)
        made = zstandard.ZstdCompressor(level=1).compress(json.dumps(new, separators=(',', ':')).encode())
        s3.put_object(Bucket=BUCKET, Key=key, Body=made, Metadata=o['Metadata'], ContentType=o['ContentType'])
        back = s3.get_object(Bucket=BUCKET, Key=key)['Body'].read()
        if json.loads(zstandard.ZstdDecompressor().decompressobj().decompress(back)) != new:
            sys.exit(f'{ds}: what was read back is not what was written; the file as it was is in {OUT}')
        print(f'{ds}: written and read back; the file as it was: {OUT}/{stamp}-before.stations.json.zst')
    print('DONE')


if __name__ == '__main__':
    main()
