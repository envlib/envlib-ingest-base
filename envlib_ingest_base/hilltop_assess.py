"""The site assessment for one Hilltop council: evidence for choosing each subhourly interval and
each station's start. Run it on a filled cache (``hilltop.cache_record``); it makes no requests.

For each site and measurement it reports the current logging interval, its logging eras by year,
the record span, whether it is active, its owner and licence, and whether it is important (from
a list the caller supplies). For each candidate interval it proposes the station's start
(``intervals.propose_start``) from the share of intervals the real resampler stores.

For each group of measurements that share an interval (flow and stage; rain), it answers the
assessment's question: which sites would each candidate interval leave out, and why (not usable,
inactive, or the logging does not fit). A site fits a candidate only if every measurement it has
in the group fits.

Outputs, written to ``out_dir``:

- ``assessment.md``: the tables, for reading;
- ``assessment.json``: everything, for plan 2's config (the interval and each station's start);
- ``sites.geojson``: one point per site with its row and ``fits_<interval>`` / ``start_<interval>``.

Usage::

    python -m envlib_ingest_base.hilltop_assess --cache ~/data/hilltop-cache --server hilltop.gdc.govt.nz_data.hts \\
        --out assessment/ --important important_sites.txt --as-of 2026-12-01
"""

from __future__ import annotations

import argparse
import json
import pathlib

import numpy as np

from envlib_ingest_base import hilltop
from envlib_ingest_base.intervals import current_interval, monthly_fit, propose_start

GROUPS = {'flow_stage': (('Flow', 'Water Level'), 'point'), 'rain': (('Rainfall',), 'sum')}
CANDIDATES = ('1min', '5min', '10min', '15min', '30min')
LICENCES = ('CC BY 4.0',)


def _latest_sites(cache_dir, server, measurement):
    d = pathlib.Path(cache_dir).expanduser() / hilltop._slug(server) / hilltop._slug(measurement.lower())
    files = sorted(d.glob('sites-*.json'))
    return json.loads(files[-1].read_text(encoding='utf-8')) if files else {}


def _eras(monthly):
    """The logging eras as runs of consecutive years with the same modal interval (seconds)."""
    by_year = {}
    for r in monthly:
        if r['modal_interval_s'] is not None:
            # weighted by the time the readings span (n x interval), not their count: one 1-min month
            # outnumbers eleven 10-min months by readings, not by time
            by_year.setdefault(r['month'][:4], []).append((r['n'] * r['modal_interval_s'], r['modal_interval_s']))
    eras = []
    for year in sorted(by_year):
        counts = {}
        for n, m in by_year[year]:
            counts[m] = counts.get(m, 0) + n
        modal = max(counts, key=counts.get)
        if eras and eras[-1]['interval_s'] == modal and int(eras[-1]['last']) == int(year) - 1:
            eras[-1]['last'] = year
        else:
            eras.append({'first': year, 'last': year, 'interval_s': modal})
    return eras


def _measure_site(cache_dir, server, measurement, site_id, statistic, candidates, *, threshold, floor):
    t, v, _q = hilltop.read_record(cache_dir, server, measurement, site_id)
    if t.size == 0:
        return None
    current = current_interval(t)
    # a sum is measured as the build will feed it: marked at the station's current interval (a
    # reading coarser than that is protected from the markers, so earlier coarse eras still show)
    slot = None if (statistic != 'sum' or not current) else np.timedelta64(int(current), 's')
    out = {
        'n': int(t.size),
        'first': str(t[0]),
        'last': str(t[-1]),
        'current_interval_s': current,
        'slot_s': None if slot is None else int(current),
        'candidates': {},
    }
    monthly_any = None
    for cand in candidates:
        monthly = monthly_fit(t, v, statistic=statistic, freq=cand, slot=slot)
        monthly_any = monthly
        start = propose_start(monthly, threshold=threshold, floor=floor)
        judged = [r for r in monthly if r['stored_frac'] is not None]
        out['candidates'][cand] = {
            'start': None if start is None else str(start),
            'latest_stored_frac': judged[-1]['stored_frac'] if judged else None,
            'monthly': [{k: r[k] for k in ('month', 'stored_frac', 'straddled')} for r in monthly],
        }
    out['monthly'] = [{k: r[k] for k in ('month', 'n', 'modal_interval_s', 'on_grid_frac')} for r in monthly_any]
    out['eras'] = _eras(monthly_any)
    return out


def assess(cache_dir, server, groups=None, *, important=(), candidates=CANDIDATES, active_days=30, as_of=None,
           threshold=0.9, floor=0.5, licences=LICENCES, usable=None) -> dict:  # fmt: skip
    """The assessment as a dict (see the module docstring); ``write`` saves its three files.

    A site may be published when its ``DataLicense`` is one of ``licences``, or, when ``usable`` is
    given, when ``usable(site_id, site_list_row)`` is true (a council's own rule, for example one that
    also accepts listed sites without the field and refuses third-party ones). Any other site is left
    out with the reason "not usable (licence)"."""
    groups = GROUPS if groups is None else groups
    as_of = np.datetime64('now', 'us') if as_of is None else np.datetime64(as_of, 'us')
    important = {str(x) for x in important}
    sites, summary = {}, {}
    for gname, (measurements, statistic) in groups.items():
        for m in measurements:
            for sid, row in _latest_sites(cache_dir, server, m).items():
                site = sites.setdefault(sid, {
                    'site_id': sid, 'name': row['SiteName'], 'lat': row['lat'], 'lon': row['lon'],
                    'owner': row.get('RecordingAuthority1'), 'licence': row.get('DataLicense'),
                    'comment': row.get('Comment'), 'important': sid in important or row['SiteName'] in important,
                    'usable': bool(usable(sid, row)) if usable else row.get('DataLicense') in licences,
                    'measurements': {}, 'uncached': {},
                })  # fmt: skip
                res = _measure_site(cache_dir, server, m, sid, statistic, candidates, threshold=threshold, floor=floor)
                if res is None:
                    # served by the SiteList but nothing cached: a reason, never a silent omission
                    site['uncached'][m] = gname
                    continue
                res['group'] = gname
                res['active'] = bool(np.datetime64(res['last'], 'us') >= as_of - np.timedelta64(active_days, 'D'))
                site['measurements'][m] = res
        summary[gname] = {}
        for cand in candidates:
            kept, left = [], []
            for sid, site in sites.items():
                mine = {m: r for m, r in site['measurements'].items() if r['group'] == gname}
                uncached = sorted(m for m, g in site['uncached'].items() if g == gname)
                if not mine and not uncached:
                    continue
                reasons = []
                if uncached:
                    reasons.append('no cached record: ' + ', '.join(uncached))
                if not site['usable']:
                    reasons.append('not usable (licence)')
                if mine and not any(r['active'] for r in mine.values()):
                    reasons.append('inactive')
                misfit = [m for m, r in mine.items() if r['candidates'][cand]['start'] is None]
                if misfit:
                    reasons.append('does not fit: ' + ', '.join(misfit))
                if reasons:
                    left.append({'site_id': sid, 'reasons': reasons, 'important': site['important']})
                else:
                    kept.append(sid)
            summary[gname][cand] = {'kept': kept, 'left_out': left}
    return (
        {
            'server': server,
            'as_of': str(as_of),
            'threshold': threshold,
            'floor': floor,
            'candidates': list(candidates),
            'groups': {g: {'measurements': list(ms), 'statistic': st} for g, (ms, st) in groups.items()},
            'licences': list(licences),
            'sites': sites,
            'summary': summary,
        }
        if sites
        else _no_sites(cache_dir, server, groups)
    )


def _no_sites(cache_dir, server, groups):
    """An assessment that found no site list at all is a mistake (a mistyped or old-layout server
    key, or an empty cache), never an empty result."""
    names = sorted({m for ms, _st in groups.values() for m in ms})
    msg = f'no SiteList saved under {pathlib.Path(cache_dir).expanduser() / hilltop._slug(server)} for {names}'
    raise ValueError(msg)


def _fmt_s(s):
    if s is None:
        return '-'
    s = float(s)
    for unit, n in (('d', 86400), ('h', 3600), ('min', 60)):
        if s >= n and s % n == 0:
            return f'{int(s // n)} {unit}'
    return f'{s:g} s'


def to_markdown(a: dict) -> str:
    lines = [f'# Site assessment: {a["server"]}', '',
             f'As of {a["as_of"][:19]} UTC. A start is proposed where the stored share stays at or above '
             f'{a["threshold"]} (one month down to {a["floor"]} is tolerated). Licences accepted: '
             f'{", ".join(a["licences"])}.', '']  # fmt: skip
    for g, info in a['groups'].items():
        lines += [f'## {g} ({", ".join(info["measurements"])}; `{info["statistic"]}`)', '',
                  '| interval | kept | left out | important left out |', '|---|---|---|---|']  # fmt: skip
        for cand in a['candidates']:
            s = a['summary'][g][cand]
            imp = [x['site_id'] for x in s['left_out'] if x['important']]
            lines.append(f'| {cand} | {len(s["kept"])} | {len(s["left_out"])} | {", ".join(imp) or "-"} |')
        lines.append('')
        for cand in a['candidates']:
            left = a['summary'][g][cand]['left_out']
            if left:
                lines += [f'**Left out at {cand}:**', '']
                for x in left:
                    site = a['sites'][x['site_id']]
                    mark = ' **(important)**' if x['important'] else ''
                    lines.append(f'- {x["site_id"]} {site["name"]}{mark}: {"; ".join(x["reasons"])}')
                lines.append('')
    lines += ['## Sites', '', '| SiteID | name | owner | licence | important | measurement | current | eras | '
              'first | last | active | ' + ' | '.join(f'start {c}' for c in a['candidates']) + ' |',
              '|' + '---|' * (11 + len(a['candidates']))]  # fmt: skip
    for sid, site in a['sites'].items():
        for m, r in site['measurements'].items():
            eras = '; '.join(f'{e["first"]}-{e["last"]} {_fmt_s(e["interval_s"])}' for e in r['eras'])
            starts = ' | '.join(r['candidates'][c]['start'] or '-' for c in a['candidates'])
            lines.append(f'| {sid} | {site["name"]} | {site["owner"] or "-"} | {site["licence"] or "-"} | '
                         f'{"yes" if site["important"] else ""} | {m} | {_fmt_s(r["current_interval_s"])} | {eras} | '
                         f'{r["first"][:10]} | {r["last"][:16]} | {"yes" if r["active"] else "no"} | '
                         f'{starts} |')  # fmt: skip
    unlicensed = [s for s in a['sites'].values() if not s['usable']]
    if unlicensed:
        lines += ['', '## Sites not usable (licence)', '']
        lines += [f'- {s["site_id"]} {s["name"]}: {s["comment"] or "(no comment)"}' for s in unlicensed]
    return '\n'.join(lines) + '\n'


def to_geojson(a: dict) -> dict:
    features = []
    for sid, site in a['sites'].items():
        props = {k: site[k] for k in ('site_id', 'name', 'owner', 'licence', 'important')}
        for g in a['groups']:
            mine = {m: r for m, r in site['measurements'].items() if r['group'] == g}
            if not mine:
                continue
            props[f'{g}_current_interval_s'] = min(
                (r['current_interval_s'] for r in mine.values() if r['current_interval_s']), default=None
            )
            props[f'{g}_active'] = any(r['active'] for r in mine.values())
            for cand in a['candidates']:
                left = {x['site_id'] for x in a['summary'][g][cand]['left_out']}
                props[f'{g}_fits_{cand}'] = sid not in left
                starts = [r['candidates'][cand]['start'] for r in mine.values()]
                props[f'{g}_start_{cand}'] = None if None in starts else max(starts)
        features.append({'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [site['lon'], site['lat']]},
                         'properties': props})  # fmt: skip
    return {'type': 'FeatureCollection', 'features': features}


def write(a: dict, out_dir) -> dict:
    """Write ``assessment.md``, ``assessment.json`` and ``sites.geojson``; return their paths."""
    out = pathlib.Path(out_dir).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    paths = {'md': out / 'assessment.md', 'json': out / 'assessment.json', 'geojson': out / 'sites.geojson'}
    paths['md'].write_text(to_markdown(a), encoding='utf-8')
    paths['json'].write_text(json.dumps(a, indent=1, ensure_ascii=False), encoding='utf-8')
    paths['geojson'].write_text(json.dumps(to_geojson(a), ensure_ascii=False), encoding='utf-8')
    return paths


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description='Assess a Hilltop council from its record cache.')
    p.add_argument('--cache', required=True)
    p.add_argument('--server', required=True, help='the cache key, HilltopSource.server (host, path and hts file)')
    p.add_argument('--out', required=True)
    p.add_argument('--important', help='a text file of SiteIDs or SiteNames, one per line')
    p.add_argument('--groups', help='JSON: {"name": [[measurement, ...], "point"|"sum"], ...}')
    p.add_argument('--as-of')
    p.add_argument('--active-days', type=int, default=30)
    p.add_argument('--threshold', type=float, default=0.9)
    p.add_argument('--floor', type=float, default=0.5)
    args = p.parse_args(argv)
    important = []
    if args.important:
        important = [
            x.strip() for x in pathlib.Path(args.important).read_text(encoding='utf-8').splitlines() if x.strip()
        ]
    groups = None if args.groups is None else {k: (tuple(v[0]), v[1]) for k, v in json.loads(args.groups).items()}
    a = assess(args.cache, args.server, groups, important=important, active_days=args.active_days, as_of=args.as_of,
               threshold=args.threshold, floor=args.floor)  # fmt: skip
    for path in write(a, args.out).values():
        print(path)  # noqa: T201 - the CLI's output


if __name__ == '__main__':
    main()
