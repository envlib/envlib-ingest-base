"""A council's active flow, stage and rain sites with the decision config.py makes for each: a table and a geojson
for QGIS. GWRC's `planning/gwrc/site_table.py`, made to read any council's config.

    uv run --project ~/git/envlib-repos/ingest/envlib-ingest-base python site_table.py CONFIG SURVEY_DIR OUT_DIR

Reads the SiteLists live (one read-only request per series) through config's own site rule, and each site's last
reading from the survey's stored MeasurementLists (SURVEY_DIR/measurement-lists.json); a site whose list is not stored
is asked again live. A site is active when its last reading is within 30 days of the survey's as_of. MeasurementList
stamps are the server's local time, so the cutoff is moved into it by config.UTC_OFFSET.

The reason for each decision is read from config, by these names: `<X>_AUTHORITIES` (the council's recording
authorities), `<X>_UNATTRIBUTED` (SiteID -> note: sites with no authority that are the council's), `NOT_USED` (name
patterns never used), and each series' `excluded` (SiteIDs, with their note from any config dict holding them). The
decision itself is always config's: `usable(site_id, row)` and the series' exclusions. The two must agree (asserted).
"""

import datetime as dt
import json
import pathlib
import re
import sys

from envlib_ingest_base import hilltop, hilltop_council


def _one(config, suffix):
    found = [getattr(config, a) for a in dir(config) if a.endswith(suffix)]
    if len(found) != 1:
        msg = f'config needs exactly one *{suffix}, found {len(found)}'
        raise ValueError(msg)
    return found[0]


def _note(config, sid):
    for a in dir(config):
        v = getattr(config, a)
        if a.isupper() and isinstance(v, dict) and sid in v and isinstance(v[sid], str):
            return v[sid]
    return ''


def main(config_path, survey_dir, out):
    out = pathlib.Path(out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    survey_dir = pathlib.Path(survey_dir).expanduser()
    config = hilltop_council.load_config(config_path)
    authorities = _one(config, '_AUTHORITIES')
    unattributed = _one(config, '_UNATTRIBUTED')
    patterns = [re.compile(p) for p in getattr(config, 'NOT_USED', ())]
    ml = json.loads((survey_dir / 'measurement-lists.json').read_text())
    as_of = dt.datetime.fromisoformat(json.loads((survey_dir / 'survey.json').read_text())['as_of'])
    sign, hh, mm = config.UTC_OFFSET[0], int(config.UTC_OFFSET[1:3]), int(config.UTC_OFFSET[4:6])
    offset = dt.timedelta(hours=hh, minutes=mm) * (1 if sign == '+' else -1)
    active = (as_of + offset - dt.timedelta(days=30)).isoformat(sep=' ')
    src = hilltop.HilltopSource(config.BASE_URL, config.HTS)
    feats, lines = [], ['| series | SiteID | site | decision | reason | authority | last reading (server time) '
                        '| measurement |', '|---|---|---|---|---|---|---|---|']  # fmt: skip
    record = getattr(config, 'MEASUREMENTS', {})  # the recorded name of each site, for a series naming several
    counts = {}
    for key, s in config.SERIES.items():
        # every name of the series (toolkit 0.13.0: a series may name several measurements)
        names = hilltop_council.names_of(config, key)
        rows = {}
        for m in names:
            for sid, row in src.site_rows(m)[0].items():
                rows.setdefault(sid, row)
        excluded = hilltop.site_excluded(s, key)
        for sid, row in sorted(rows.items(), key=lambda kv: kv[1]['SiteName']):
            name = row['SiteName']
            if name in ml:
                last = max((r.get('To') or '' for r in ml[name] if r['MeasurementName'] in names), default='')
            else:
                live = src.ht.get_measurement_list(name)
                sel = live[live['MeasurementName'].isin(names)]
                last = str(sel['To'].max()) if len(sel) else ''
            if last < active:
                continue
            auth = row.get('RecordingAuthority1')
            if not config.usable(sid, row):
                decision = 'left out'
                if any(p.search(name) for p in patterns):
                    reason = 'name pattern (NOT_USED)'
                elif auth and auth not in authorities:
                    reason = f'authority {auth!r}'
                elif not auth and sid not in unattributed:
                    reason = 'no authority, not listed as the council\'s'
                else:
                    reason = _note(config, sid) or 'site rule'
            elif sid in excluded:
                decision, reason = 'left out', f'{key} only: {_note(config, sid)}'
            else:
                decision = 'kept'
                reason = f'no authority: {unattributed[sid]}' if not auth else ''
            assert (decision == 'kept') == (config.usable(sid, row) and sid not in excluded), (sid, name)
            counts[(key, decision)] = counts.get((key, decision), 0) + 1
            meas = names[0] if len(names) == 1 else record.get(key, {}).get(sid, {}).get('name', '')
            meas = meas if decision == 'kept' else ''
            lines.append(f'| {key} | {sid} | {name} | {decision} | {reason} | {auth} | {last[:16]} | {meas} |')
            feats.append({'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [row['lon'], row['lat']]},
                          'properties': {'series': key, 'site_id': sid, 'name': name, 'decision': decision,
                                         'reason': reason, 'authority': auth, 'last': last[:16],
                                         'measurement': meas}})  # fmt: skip
    (out / 'sites-proposed.md').write_text('\n'.join(lines) + '\n')
    (out / 'sites-proposed.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': feats}, indent=1))
    for k, n in sorted(counts.items()):
        print(k, n)


if __name__ == '__main__':
    main(*sys.argv[1:])
