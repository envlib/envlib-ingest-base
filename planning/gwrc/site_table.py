"""GWRC's active flow, stage and rain sites with the decision config.py makes for each: a table and a geojson for QGIS.

    uv run --project ~/git/envlib-repos/ingest/envlib-ingest-base python site_table.py \
        ~/git/envlib-repos/ingest/envlib-ingest-gwrc/config.py OUT_DIR

Reads the SiteLists live (three read-only requests) through config's own adapter rule, and each site's last reading
from the survey's stored MeasurementLists (beside this script). A site is active when its last reading is within 30
days of the survey (2026-12-08); a site whose list is not stored is asked again live.
"""

import json
import pathlib
import re
import sys

from envlib_ingest_base import hilltop, hilltop_council

HERE = pathlib.Path(__file__).parent
ACTIVE = '2026-11-08'


def main(config_path, out):
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    config = hilltop_council.load_config(config_path)
    ml = json.loads((HERE / 'measurement-lists.json').read_text())
    src = hilltop.HilltopSource(config.BASE_URL, config.HTS)
    patterns = [re.compile(p) for p in config.NOT_USED]
    feats, lines = [], ['| series | SiteID | site | decision | reason | authority | licence | last reading |',
                        '|---|---|---|---|---|---|---|---|']  # fmt: skip
    counts = {}
    for key, s in config.SERIES.items():
        m = s['measurement']
        rows, _nc, _p = src.site_rows(m)
        excluded = hilltop.site_excluded(s, key)
        for sid, row in sorted(rows.items(), key=lambda kv: kv[1]['SiteName']):
            name = row['SiteName']
            if name in ml:
                last = max((r.get('To') or '' for r in ml[name] if r['MeasurementName'] == m), default='')
            else:
                live = src.ht.get_measurement_list(name)
                sel = live[live['MeasurementName'] == m]
                last = str(sel['To'].max()) if len(sel) else ''
            if last < ACTIVE:
                continue
            auth = row.get('RecordingAuthority1')
            if auth not in config.GW_AUTHORITIES:
                decision, reason = 'left out', f'authority {auth!r}'
            elif any(p.search(name) for p in patterns):
                decision, reason = 'left out', 'name (bore or backup logger)'
            elif sid in excluded:
                decision, reason = 'left out', f'not a river ({key} only)'
            else:
                assert config.usable(sid, row), (sid, name)  # the table and config's rule must agree
                decision, reason = 'kept', ''
            counts[(key, decision)] = counts.get((key, decision), 0) + 1
            lines.append(f'| {key} | {sid} | {name} | {decision} | {reason} | {auth} | {row.get("DataLicense")} | '
                         f'{last[:16]} |')  # fmt: skip
            feats.append({'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [row['lon'], row['lat']]},
                          'properties': {'series': key, 'site_id': sid, 'name': name, 'decision': decision,
                                         'reason': reason, 'authority': auth, 'licence': row.get('DataLicense'),
                                         'last': last[:16]}})  # fmt: skip
    (out / 'sites-proposed.md').write_text('\n'.join(lines) + '\n')
    (out / 'sites-proposed.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': feats}, indent=1))
    for k, n in sorted(counts.items()):
        print(k, n)


if __name__ == '__main__':
    main(*sys.argv[1:])
