"""Which of a council's active rain gauges are already in envlib as FENZ's (commons), ESNZ's or MetService's
(restricted) stations: the nearest envlib station to each gauge, with its name and distance. Run for every new
Hilltop council once its site table exists (envlib-ingest-base OPEN_WORK, "Survey each remaining Hilltop council
before its plan"): a council server carries other networks' gauges, often without an authority, and taking one
would publish a station envlib already has. First run for TDC and TRC (2026-12-11); this copy reads the profile of
this folder's council_profile.py, whose measurements are named per council.

    uv run --project ~/git/envlib-repos/ingest/envlib-ingest-base python rain_overlap.py \
        SURVEY_DIR SITES_PROPOSED_MD OUT.json

SURVEY_DIR holds the council's profile.json (council_profile.py); SITES_PROPOSED_MD is the decision table
(site_table.py, assessment/sites-proposed.md). The hourly precipitation collections' locations are read from the
public and restricted APIs (read-only; the restricted service token is read from ~/.envlib/restricted-api.toml and
never printed). A FENZ station can sit kilometres from the council's copy of it (the two sources' coordinates
differ), so read the names as well as the distances.
"""

import json
import math
import pathlib
import sys
import tomllib
import urllib.request

PUBLIC = 'https://api.envlib.xyz'
COLLECTIONS = {'fenz': ('public', '6edf6b048d948da10bf6ba9e'), 'esnz': ('restricted', 'a341d4999ee766248f744935'),
               'metservice': ('restricted', '38b76a9f97a45848d0f87039')}  # fmt: skip
NEAR_KM = 2.0


def get(where, path):
    headers = {'User-Agent': 'envlib-check'}
    base = PUBLIC
    if where == 'restricted':
        t = tomllib.loads(pathlib.Path('~/.envlib/restricted-api.toml').expanduser().read_text())['access']
        base = t['url'].rstrip('/')
        headers |= {'CF-Access-Client-Id': t['client_id'], 'CF-Access-Client-Secret': t['client_secret']}
    req = urllib.request.Request(base + path, headers=headers)
    return json.load(urllib.request.urlopen(req, timeout=120))


def km(a, b):
    (lon1, lat1), (lon2, lat2) = a, b
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def main(survey_dir, sites_md, out):
    envlib = []
    for owner, (where, cid) in COLLECTIONS.items():
        d = get(where, f'/collections/{cid}/locations?f=json')
        for f in d['features']:
            pr = f.get('properties', {})
            envlib.append({'owner': owner, 'id': f.get('id'), 'name': pr.get('label'), 'ref': pr.get('station_ref'),
                           'coords': f['geometry']['coordinates'][:2]})  # fmt: skip
    print({o: sum(e['owner'] == o for e in envlib) for o in COLLECTIONS})
    prof = json.loads((pathlib.Path(survey_dir).expanduser() / 'profile.json').read_text())
    decisions = {}
    for line in pathlib.Path(sites_md).expanduser().read_text().splitlines():
        cells = [c.strip() for c in line.strip('|').split('|')]
        if len(cells) == 7 and cells[0] == 'rain':  # noqa: PLR2004
            # keyed by SiteID and name: SiteIDs alone recur across councils' servers (a TDC profile matched two
            # gauges of TRC's table by SiteID, 2026-12-11)
            decisions[(cells[1], cells[2])] = (cells[3], cells[4], cells[5])
    rows, seen = [], set()
    # the rain series' measurement name differs by council (WCRC: `Rainfall (raw)`), so every profiled measurement is
    # searched, and a site listed under two of them counts once
    for s in (s for m in prof['measurements'].values() for s in m['sites']):
        key = (s['site_id'], s['name'])
        if key not in decisions or key in seen:
            continue
        seen.add(key)
        near = min(envlib, key=lambda e: km((s['lon'], s['lat']), e['coords']))
        d = km((s['lon'], s['lat']), near['coords'])
        rows.append({'site_id': s['site_id'], 'name': s['name'], 'decision': decisions[(s['site_id'], s['name'])],
                     'nearest': near, 'km': round(d, 2)})  # fmt: skip
    if not rows:
        msg = f'no active rain gauge of {survey_dir} is in {sites_md}: wrong pair of files?'
        raise SystemExit(msg)
    rows.sort(key=lambda r: r['km'])

    def show(r):
        dec, why, auth = r['decision']
        print(f"  {r['km']:6.2f} km  {r['name']} [{auth}; {dec}{': ' + why if why else ''}]  ~  "
              f"{r['nearest']['owner']}: {r['nearest']['name']} ({r['nearest']['ref']})")

    print(f'{len(rows)} active rain gauges. Within {NEAR_KM} km of an envlib station (a kept one is a possible '
          'duplicate):')
    for r in rows:
        if r['km'] <= NEAR_KM:
            show(r)
    print(f'Left out and further than {NEAR_KM} km (compare the names: a station can sit km from its copy):')
    for r in rows:
        if r['km'] > NEAR_KM and r['decision'][0] == 'left out':
            show(r)
    pathlib.Path(out).expanduser().write_text(json.dumps(rows, indent=1))


if __name__ == '__main__':
    main(*sys.argv[1:])
