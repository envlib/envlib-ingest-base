"""A council's flow, stage and rain sites by authority, licence and activity, joined to its survey's MeasurementLists.

    uv run --project ~/git/envlib-repos/ingest/envlib-ingest-base python council_profile.py BASE_URL HTS SURVEY_DIR \
        OFFSET_HOURS MEASUREMENT [MEASUREMENT ...]

TDC/TRC's `planning/tdc-trc/council_profile.py`, with the measurement names as arguments: ES serves stage as
`Water Level`, and WCRC serves each kind under several sensor names (`Flow (bubbler 1)`, `Rainfall (raw)`).

Reads each named measurement's SiteList live (read-only) and each site's last reading from
SURVEY_DIR/measurement-lists.json.
Active: last reading within 30 days before the survey's as_of (UTC), compared in the server's local time. Future: last reading more than 1 h after as_of.
Writes SURVEY_DIR/profile.json and prints a summary.
"""

import collections
import datetime as dt
import json
import pathlib
import sys

from envlib_ingest_base import hilltop

def main(base_url, hts, survey_dir, offset_hours, *measurements):
    if not measurements:
        msg = 'name at least one measurement'
        raise SystemExit(msg)
    d = pathlib.Path(survey_dir).expanduser()
    sv = json.loads((d / 'survey.json').read_text())
    ml = json.loads((d / 'measurement-lists.json').read_text())
    as_of = dt.datetime.fromisoformat(sv['as_of'])
    # MeasurementList stamps are the server's fixed local time (each survey's clock check); compare in it
    local = as_of + dt.timedelta(hours=float(offset_hours))
    active_from = (local - dt.timedelta(days=30)).isoformat(sep=' ')
    future_from = (local + dt.timedelta(hours=1)).isoformat(sep=' ')
    src = hilltop.HilltopSource(base_url, hts)
    # the cutoffs are stored so that siteinfo.py and rain_overlap.py read the same "active" as this script
    out = {'as_of': sv['as_of'], 'active_from': active_from, 'future_from': future_from, 'measurements': {}}
    for m in measurements:
        rows, no_coords, problems = src.site_rows(m)
        sites = []
        for sid, row in rows.items():
            name = row['SiteName']
            lst = ml.get(name)
            last = None if lst is None else max((r.get('To') or '' for r in lst if r['MeasurementName'] == m),
                                                 default='')
            units = None if lst is None else sorted({str(r.get('Units')) for r in lst if r['MeasurementName'] == m})
            sites.append({'site_id': sid, 'name': name, 'authority': row.get('RecordingAuthority1'),
                          'licence': row.get('DataLicense'), 'site_type': row.get('SiteType'), 'last': last,
                          'units': units, 'lon': row['lon'], 'lat': row['lat']})
        active = [s for s in sites if s['last'] and active_from <= s['last'] <= future_from]
        future = [s for s in sites if s['last'] and s['last'] > future_from]
        unlisted = [s for s in sites if s['last'] is None]
        out['measurements'][m] = {'rows': len(rows), 'no_coords': len(no_coords), 'problems': [p['message'] for p in problems],
                  'sites': sites}
        print(f'== {m}: {len(rows)} rows with SiteID and coordinates, {len(no_coords)} without coordinates, '
              f'{len(problems)} problems, {len(active)} active, {len(future)} last reading in the future, '
              f'{len(unlisted)} not in the stored MeasurementLists')
        for p in problems[:5]:
            print('   problem:', p['message'][:160])
        for key in ('authority', 'licence', 'site_type'):
            c = collections.Counter(str(s[key]) for s in active)
            print(f'   active by {key}:', dict(c.most_common()))
        print('   active units:', dict(collections.Counter(','.join(s['units'] or []) for s in active)))
        for s in future:
            print(f'   future: {s["site_id"]} {s["name"]} last {s["last"]} authority {s["authority"]}')
    (d / 'profile.json').write_text(json.dumps(out, indent=1, default=str))


if __name__ == '__main__':
    main(*sys.argv[1:])
