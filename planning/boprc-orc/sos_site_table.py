"""The site table for an SOS council's review: `assessment/sites-proposed.md` and `.geojson` (the WCRC table's shape).

    uv run python sos_site_table.py COUNCIL_REPO [--overlap FILE] [--active-days 30]

Run from the council repo's environment (`uv run --project COUNCIL_REPO`). It reads the council's config, makes one
listing request and one feature-list request to the council's server (through the toolkit's `sos.SosSource`), and
reads the raw cache (`hilltop.read_record`). One row per series and site:

- every site listed under one of the series' configured names;
- every other site whose listing holds the series' parameter under another label (derived or variant series only),
  when that label's listed end is within `--active-days` of the listing's newest end (the listing is a snapshot);
- `decision` is `kept`, or `left out` with the reason: excluded in config (its reason), no usable point (`[0, 0]` or
  none), the configured names list it but the 60-day cache holds no reading within `--active-days` of the cache's newest,
  or only another label is served (named);
- `measurement` is the name the site is read under (`stations.py`'s MEASUREMENTS when recorded, else the first configured
  name listing it), `labels` every label of the parameter at the site, `last` the newest cached reading (UTC);
- with `--overlap` (`hilltop_council overlap`'s JSON), each rain row also names the nearest station of another owner
  in envlib and its distance.
"""

import argparse
import json
import pathlib
import sys

import numpy as np

from envlib_ingest_base import hilltop, hilltop_council, sos


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('repo')
    ap.add_argument('--overlap')
    ap.add_argument('--active-days', type=float, default=30)
    a = ap.parse_args()
    repo = pathlib.Path(a.repo).expanduser().resolve()
    config = hilltop_council.load_config(repo / 'config.py')
    if hilltop_council.source_kind(config) != 'sos':
        sys.exit('not an SOS council (config.SOURCE)')
    src = hilltop_council.source(config)
    lst = src.listing()
    feats = src.features()
    server = hilltop_council.server_key(config)
    excluded_cfg = dict(getattr(config, 'EXCLUDED', {}))
    recorded = getattr(config, 'MEASUREMENTS', {}) or {}
    near = {}
    if a.overlap:
        for r in json.loads(pathlib.Path(a.overlap).expanduser().read_text())['rows']:
            if r.get('site_id') and r.get('nearest'):
                n = r['nearest']
                near[r['site_id']] = f'{n["owner"]}: {n["name"]} ({n["ref"]}), {r["km"]} km'
    window = np.timedelta64(int(a.active_days * 86400), 's')
    rows = []
    for key, s in config.SERIES.items():
        names = [n for n, _u in hilltop.series_names(s, key)]
        params = {n.split('.', 1)[0] for n in names}
        # the newest listed end among this parameter's offerings: the whole listing's newest is a future-dated annual
        # total (2026-12-31 at ORC), which no live series reaches
        listed_end = lst[lst['offering'].str.split('.').str[0].isin(params)]['toDate'].max()
        excluded = hilltop.site_excluded(s, key) | set(excluded_cfg)
        by_site = {}
        for rec in lst.to_dict('records'):
            off = rec['offering']
            head, _, sid = off.rpartition('@')
            param, _, label = head.partition('.')
            if param not in params:
                continue
            active_listing = rec['toDate'] is not None and rec['toDate'] >= listed_end - window
            by_site.setdefault(sid, {})[head] = active_listing
        newest = {}
        for sid, labels in by_site.items():
            for n in names:
                if n in labels:
                    t, _v, _q = hilltop.read_record(config.CACHE_DIR, server, n, sid)
                    if t.size:
                        newest[(sid, n)] = t[-1]
        cache_newest = max(newest.values()) if newest else None
        for sid, labels in sorted(by_site.items()):
            mine = [n for n in names if n in labels]
            if not mine and not any(labels.values()):
                continue  # another label only, and inactive: not a candidate
            f = feats.get(sid, {})
            rec_name = recorded.get(key, {}).get(sid, {}).get('name')
            measurement = rec_name or (mine[0] if mine else '')
            last = newest.get((sid, measurement)) if measurement else None
            if sid in excluded:
                decision, reason = 'left out', excluded_cfg.get(sid, 'excluded in config')
            elif not mine:
                decision, reason = 'left out', f'serves only {sorted(labels)} (not a configured raw label)'
            elif f.get('lat') is None:
                decision, reason = 'left out', 'no usable point ([0, 0] or none)'
            elif last is None or cache_newest is None or last < cache_newest - window:
                decision, reason = 'left out', f'no reading within {a.active_days:g} days of the cache\'s newest'
            elif not config.usable(sid, {'SiteName': f.get('SiteName'), 'SiteID': sid}):
                decision, reason = 'left out', 'the site rule refuses it'
            else:
                decision, reason = 'kept', ''
            rows.append({'series': key, 'site_id': sid, 'name': sos.strip_id(f.get('SiteName') or '', sid),
                         'decision': decision, 'reason': reason, 'measurement': measurement,
                         'labels': ', '.join(sorted(labels)), 'last': '' if last is None else str(last)[:16],
                         'near': near.get(sid, '') if s['variable'] == 'precipitation' else '',
                         'lat': f.get('lat'), 'lon': f.get('lon')})  # fmt: skip
    out = repo / 'assessment'
    out.mkdir(exist_ok=True)
    feats_out = [{'type': 'Feature', 'properties': {k: v for k, v in r.items() if k not in ('lat', 'lon')},
                  'geometry': None if r['lat'] is None else {'type': 'Point', 'coordinates': [r['lon'], r['lat']]}}
                 for r in rows]  # fmt: skip
    (out / 'sites-proposed.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': feats_out},
                                                           indent=1, ensure_ascii=False))  # fmt: skip
    cols = ['series', 'site_id', 'name', 'decision', 'reason', 'measurement', 'labels', 'last', 'near']
    head = ['series', 'SiteID', 'site', 'decision', 'reason', 'measurement', 'labels at the site',
            'last reading (UTC)', 'nearest other-owner station']  # fmt: skip
    lines = ['| ' + ' | '.join(head) + ' |', '|' + '---|' * len(head)]
    lines += ['| ' + ' | '.join(str(r[c]) for c in cols) + ' |' for r in rows]
    (out / 'sites-proposed.md').write_text('\n'.join(lines) + '\n')
    kept = {k: sum(1 for r in rows if r['series'] == k and r['decision'] == 'kept') for k in config.SERIES}
    print(f'{len(rows)} rows; kept {kept}; written to {out}/sites-proposed.md and .geojson')


if __name__ == '__main__':
    main()
