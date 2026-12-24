"""HRC's active flow, stage and rain sites with config.py's decision for each: a table, and a geojson for QGIS.

    python site_map.py <envlib-ingest-hrc/config.py> <survey folder> <out folder>       (toolkit 0.17.0 or later)

planning/es-wcrc/site_table.py for a council whose site rule includes the licence, with two additions: a third decision, 'to
decide', for the sites in TO_DECIDE below (config's own decision for them is in `config_now`), and a value on each point that shows the odd
ones: `stage_m`, the newest stage reading, and `rain_14d_mm`, the rain of the last 14 days. Read-only: one SiteList per series and one
short data request per stage or rain site, two at a time. A site is active when its last reading is within 30 days of the survey."""
import collections, concurrent.futures as cf, datetime as dt, json, pathlib, sys
import numpy as np
from envlib_ingest_base import hilltop, hilltop_council

TO_DECIDE = {}  # (series or None for all, SiteID): why. All were settled on 2026-12-24 (README.md)


def main(config_path, survey_dir, out):
    out = pathlib.Path(out).expanduser(); out.mkdir(parents=True, exist_ok=True)
    survey_dir = pathlib.Path(survey_dir).expanduser()
    config = hilltop_council.load_config(config_path)
    ml = json.loads((survey_dir / 'measurement-lists.json').read_text())
    as_of = dt.datetime.fromisoformat(json.loads((survey_dir / 'survey.json').read_text())['as_of'])
    active = (as_of + dt.timedelta(hours=12) - dt.timedelta(days=30)).isoformat(sep=' ')
    src = hilltop.HilltopSource(config.BASE_URL, config.HTS, utc_offset=config.UTC_OFFSET)
    now = np.datetime64(as_of, 's')
    rows = []
    for key, s in config.SERIES.items():
        name = s['measurement']; excluded = hilltop.site_excluded(s, key)
        for sid, row in src.site_rows(name)[0].items():
            last = max((r['To'] or '' for r in ml.get(row['SiteName'], []) if r['MeasurementName'] == name), default='')
            if last < active: continue
            ok = config.usable(sid, row); auth, lic = row.get('RecordingAuthority1'), row.get('DataLicense')
            if ok and sid in excluded: now_, why = 'left out', f'{key} only: ' + ('not a river' if key == 'stage' else 'by ruling')
            elif ok: now_, why = 'kept', config.HRC_OPEN_BY_RULING.get(sid) or (f'authority {auth}, by ruling' if sid in config.OTHER_AGENCY_BY_RULING else '')
            elif sid in config.NOT_USED: now_, why = 'left out', 'not on HRC\'s website'
            else: now_, why = 'left out', f'authority {auth}' if auth not in config.HRC_AUTHORITIES else f'licence {lic or "none given"}'
            ask = TO_DECIDE.get((key, sid)) or TO_DECIDE.get((None, sid))
            rows.append(dict(series=key, site_id=sid, name=row['SiteName'], decision='to decide' if ask else now_, reason=ask or why, config_now=now_,
                             authority=auth, licence=lic, last=last[:16], altitude=row.get('Altitude'), lon=row['lon'], lat=row['lat']))

    def value(r):
        if r['series'] == 'flow' or (r['decision'] == 'left out' and 'authority' in r['reason']): return {}
        s = config.SERIES[r['series']]; end = np.datetime64(r['last'], 's') - np.timedelta64(12, 'h')
        start = end - np.timedelta64(3, 'h') if r['series'] == 'stage' else now - np.timedelta64(14, 'D')
        try:
            m = src.measurement(r['name'], s['measurement'], variable=s['variable'], statistic=s['statistic'])
            t, v, _q, _n = src.fetch(r['name'], m, start, end if r['series'] == 'stage' else now)
        except Exception as e: return {'value_error': f'{type(e).__name__}: {str(e)[:80]}'}
        if not t.size: return {}
        return {'stage_m': round(float(v[-1]), 3)} if r['series'] == 'stage' else {'rain_14d_mm': round(float(v.sum()), 1)}

    with cf.ThreadPoolExecutor(2) as ex:
        for r, v in zip(rows, ex.map(value, rows)): r.update(v)
    missing = set(TO_DECIDE) - {(k, r['site_id']) for r in rows for k in (r['series'], None)}
    assert not missing, f'a site to decide is not on the map: {missing}'
    rows.sort(key=lambda r: (r['series'], ('to decide', 'kept', 'left out').index(r['decision']), r['name']))
    cols = ['series', 'site_id', 'name', 'decision', 'reason', 'config_now', 'authority', 'licence', 'stage_m', 'rain_14d_mm', 'last', 'altitude']
    lines = [f'| {" | ".join(cols)} |', '|' + '---|' * len(cols)] + [f'| {" | ".join(str(r.get(c) if r.get(c) is not None else "") for c in cols)} |' for r in rows]
    (out / 'sites-proposed.md').write_text('\n'.join(lines) + '\n')
    feats = [{'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [r['lon'], r['lat']]}, 'properties': {c: r.get(c) for c in cols}} for r in rows]
    (out / 'sites-proposed.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': feats}, indent=1, ensure_ascii=False))
    for k, n in sorted(collections.Counter((r['series'], r['decision']) for r in rows).items()): print(k, n)
    for r in rows:
        if r['decision'] == 'to decide': print('?', r['series'], r['site_id'], r['name'], r.get('stage_m', ''), r.get('rain_14d_mm', ''), r['last'], '|', r['reason'])
    print('errors', [(r['name'], r['value_error']) for r in rows if r.get('value_error')])


if __name__ == '__main__':
    main(*sys.argv[1:])
