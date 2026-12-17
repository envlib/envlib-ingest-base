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
from envlib_ingest_base.intervals import (
    EVENT_SHARE_FLAG,
    current_interval,
    event_fit,
    event_share,
    monthly_fit,
    propose_start,
)
from envlib_ingest_base.resample import _freq_us

# flow and stage are time-weighted means (Mike, 2026-12-01), judged by the mean's one fit rule (0.12.0); a council
# passes its own groups, derived from its datasets (hilltop_council)
GROUPS = {'flow_stage': (('Flow', 'Water Level'), 'mean'), 'rain': (('Rainfall',), 'sum')}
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


def _event_evidence(t, v) -> dict:
    """For a rain record: whether it logs events (tips) rather than slot totals, and the evidence for choosing the
    event sum's ``max_gap``: the heartbeat interval (modal spacing of the zero readings), the commonest tip sizes,
    and how many silences exceed 1, 2 and 3 h."""
    share = event_share(t, v)
    ti = t.astype('int64')
    zeros = ti[v == 0]
    hb = None
    if zeros.size > 1:
        d, c = np.unique(np.diff(zeros), return_counts=True)
        hb = float(d[np.argmax(c)]) / 1e6
    sizes, counts = np.unique(np.round(v[v > 0], 3), return_counts=True)
    top = sorted(zip(counts.tolist(), sizes.tolist(), strict=True), reverse=True)[:3]
    gaps = np.diff(ti) / 3.6e9 if ti.size > 1 else np.empty(0)
    return {
        'event_share': share,
        'events': None if share is None else bool(share > EVENT_SHARE_FLAG),
        'heartbeat_s': hb,
        'tip_sizes': [[s, n] for n, s in top],
        'silences_over_h': {str(h): int((gaps > h).sum()) for h in (1, 2, 3)},
    }


def _measure_site(cache_dir, server, measurement, site_id, statistic, candidates, *, threshold, floor, factor=1.0,
                  event=None, clock=None):  # fmt: skip
    """One site's record under one measurement. ``event`` (``{'freq', 'max_gap', 'live_gap'}``, 0.13.0): the
    measurement logs events and feeds a subhourly dataset at ``freq``, so that candidate is judged by the event fit
    (``intervals.event_fit``) at the dataset's ``max_gap``; the other candidates keep the slot fit. ``clock``
    (``(entries, utc_offset)``, 0.14.0): the site's ``hilltop.site_clocks`` entries, applied as the adapter applies
    them."""
    t, v, _q = hilltop.read_record(cache_dir, server, measurement, site_id)
    if clock is not None and clock[0]:
        tt = hilltop.site_times(clock[0], clock[1], t)
        keep = ~np.isnat(tt)
        t, v, _q = hilltop._dedupe(tt[keep], v[keep], _q[keep])[:3]  # the adapter's own rule (_true_times)
    if t.size == 0:
        return None
    v = v * factor  # a configured unit correction (hilltop.site_factors), as the adapter applies it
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
        'factor': factor,
        # the values over the cache, to check units by eye and on the map (a site served in the wrong unit sits
        # orders of magnitude off its neighbours: MDC's Doctors Creek, L/s under m3/sec)
        'median': float(np.median(v)),
        'min': float(np.min(v)),
        'max': float(np.max(v)),
        'candidates': {},
    }
    if statistic == 'sum':
        out |= _event_evidence(t, v)
    monthly_any = None
    for cand in candidates:
        by_events = event is not None and cand == event['freq']
        if by_events:
            monthly = event_fit(t, v, freq=cand, max_gap=event['max_gap'], live_gap=event['live_gap'], monthly=True)
        else:
            monthly = monthly_fit(t, v, statistic=statistic, freq=cand, slot=slot)
            monthly_any = monthly
        start = propose_start(monthly, threshold=threshold, floor=floor)
        if statistic == 'mean' and (current is None or current > _freq_us(cand) / 1e6):
            # a mean fits only logging at or finer than the interval: a station that logs coarser NOW gets no start,
            # whatever its older months say (code review mdc-gaps-code-1, finding 1)
            start = None
        judged = [r for r in monthly if r['stored_frac'] is not None]
        out['candidates'][cand] = {
            'start': None if start is None else str(start),
            'latest_stored_frac': judged[-1]['stored_frac'] if judged else None,
            'monthly': [{k: r[k] for k in ('month', 'stored_frac', 'straddled')} for r in monthly],
        }
        if by_events:
            out['candidates'][cand]['rule'] = f'events at max_gap {event["max_gap"]}'
    if monthly_any is None:  # every candidate judged by events: the logging eras still come from the slot measure
        monthly_any = monthly_fit(t, v, statistic=statistic, freq=candidates[0], slot=slot)
    out['monthly'] = [{k: r[k] for k in ('month', 'n', 'modal_interval_s', 'on_grid_frac')} for r in monthly_any]
    out['eras'] = _eras(monthly_any)
    return out


def assess(cache_dir, server, groups=None, *, important=(), candidates=CANDIDATES, active_days=30, as_of=None,
           threshold=0.9, floor=0.5, licences=LICENCES, usable=None, factors=None, excluded=None, events=None,
           chosen=None, clocks=None, utc_offset='+12:00') -> dict:  # fmt: skip
    """The assessment as a dict (see the module docstring); ``write`` saves its three files.

    ``clocks`` (0.14.0): the council's ``hilltop.site_clocks`` table, each site's readings put on its true UTC as the
    adapter puts them (``utc_offset`` is the server's). The standalone command has no config, so it reads every site
    on the server's offset.

    A site may be published when its ``DataLicense`` is one of ``licences``, or, when ``usable`` is
    given, when ``usable(site_id, site_list_row)`` is true (a council's own rule, for example one that
    also accepts listed sites without the field and refuses third-party ones). Any other site is left
    out with the reason "not usable (licence)", or "not usable (site rule)" under ``usable``.

    ``factors`` (``{measurement: {site_id: factor}}``): the council's per-site unit corrections
    (``hilltop.site_factors``), applied to the cached values as the adapter applies them.

    ``excluded`` (``{measurement: {site_id}}``): each series' exclusions (``hilltop.site_excluded``). An excluded
    measurement is not measured for that site and is named in the site's ``excluded``; the site is judged on its
    other measurements in the group, and is left out with the reason "excluded by config" when it has none.

    ``events`` (``{measurement: {'freq', 'max_gap', 'live_gap'}}``, 0.13.0): event-logged measurements feeding a
    subhourly dataset, judged at that interval by the event fit (``_measure_site``).

    ``chosen`` (``{measurement: {site_id}}``, 0.13.0): for a series that names several measurements, the sites whose
    resolved name is each one (``hilltop.resolve``). A site listed under a measurement not chosen for it is neither
    measured nor reported under that measurement: it is judged on its chosen one."""
    groups = GROUPS if groups is None else groups
    events = events or {}
    chosen = {m: {str(s) for s in ids} for m, ids in (chosen or {}).items()}
    factors = factors or {}
    excluded = {m: {str(s) for s in ids} for m, ids in (excluded or {}).items()}
    as_of = np.datetime64('now', 'us') if as_of is None else np.datetime64(as_of, 'us')
    important = {str(x) for x in important}
    sites, summary = {}, {}
    rule = 'site rule' if usable else 'licence'
    for gname, (measurements, statistic) in groups.items():
        for m in measurements:
            for sid, row in _latest_sites(cache_dir, server, m).items():
                if m in chosen and sid not in chosen[m]:
                    continue  # judged on the measurement resolved for it
                site = sites.setdefault(sid, {
                    'site_id': sid, 'name': row['SiteName'], 'lat': row['lat'], 'lon': row['lon'],
                    'owner': row.get('RecordingAuthority1'), 'licence': row.get('DataLicense'),
                    'comment': row.get('Comment'), 'important': sid in important or row['SiteName'] in important,
                    'usable': bool(usable(sid, row)) if usable else row.get('DataLicense') in licences,
                    'measurements': {}, 'uncached': {}, 'excluded': {},
                })  # fmt: skip
                if sid in excluded.get(m, ()):
                    site['excluded'][m] = gname
                    continue
                res = _measure_site(cache_dir, server, m, sid, statistic, candidates, threshold=threshold, floor=floor,
                                    factor=float(factors.get(m, {}).get(sid, 1.0)), event=events.get(m),
                                    clock=((clocks or {}).get(str(sid)), utc_offset))  # fmt: skip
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
                    out = sorted(m for m, g in site['excluded'].items() if g == gname)
                    if out:  # every measurement it serves in this group is excluded: a reason, never an omission
                        left.append({'site_id': sid, 'reasons': ['excluded by config: ' + ', '.join(out)],
                                     'important': site['important']})  # fmt: skip
                    continue
                reasons = []
                if uncached:
                    reasons.append('no cached record: ' + ', '.join(uncached))
                if not site['usable']:
                    reasons.append(f'not usable ({rule})')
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
            'rule': rule,
            'factors': {m: dict(f) for m, f in factors.items()},
            'excluded': {m: sorted(ids, key=lambda x: (len(x), x)) for m, ids in excluded.items()},
            **({'events': events} if events else {}),
            **({'chosen': {m: sorted(ids, key=lambda x: (len(x), x)) for m, ids in chosen.items()}} if chosen else {}),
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
    rule = a.get('rule', 'licence')
    usable = (f'Licences accepted: {", ".join(a["licences"])}.' if rule == 'licence'
              else "Usable sites: the council's site rule.")  # fmt: skip
    lines = [f'# Site assessment: {a["server"]}', '',
             f'As of {a["as_of"][:19]} UTC. A start is proposed where the stored share stays at or above '
             f'{a["threshold"]} (one month down to {a["floor"]} is tolerated). {usable}', '']  # fmt: skip
    for m, ids in (a.get('excluded') or {}).items():
        if ids:
            lines += [f'Excluded from `{m}` by config (not measured there): {", ".join(ids)}.', '']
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
    lines += _values_table(a) + _events_table(a)
    unlicensed = [s for s in a['sites'].values() if not s['usable']]
    if unlicensed:
        lines += ['', f'## Sites not usable ({rule})', '']
        lines += [f'- {s["site_id"]} {s["name"]}: {s["comment"] or "(no comment)"}' for s in unlicensed]
    return '\n'.join(lines) + '\n'


def _values_table(a: dict) -> list:
    """Each flow and stage site's median and range over the cache, largest median first: a site served in the
    wrong unit stands out (MDC's Doctors Creek, L/s under m3/sec, topped MDC's flow at twice the Wairau's
    median). Read it with the map (``sites.geojson`` carries the same values)."""
    out = []
    for g, info in a['groups'].items():
        if info['statistic'] == 'sum':
            continue
        for m in info['measurements']:
            rows = [(r['median'], sid, s['name'], r['min'], r['max'], r.get('factor', 1.0))
                    for sid, s in a['sites'].items() if (r := s['measurements'].get(m)) is not None]  # fmt: skip
            if not rows:
                continue
            out += ['', f'## Values: {m} ({g}), largest median first', '',
                    '| median | min | max | SiteID | name | factor |', '|---|---|---|---|---|---|']  # fmt: skip
            for med, sid, name, lo, hi, f in sorted(rows, key=lambda x: -x[0]):
                out.append(f'| {med:.4g} | {lo:.4g} | {hi:.4g} | {sid} | {name} | {"" if f == 1.0 else f"{f:g}"} |')
    return out


def _events_table(a: dict) -> list:
    """For each rain site: whether it logs each tip as an event (``intervals.event_share`` above
    ``EVENT_SHARE_FLAG``), and the evidence for the event sum's ``max_gap`` (heartbeat interval, silences)."""
    out = []
    for g, info in a['groups'].items():
        if info['statistic'] != 'sum':
            continue
        rows = []
        for sid, s in a['sites'].items():
            for m, r in s['measurements'].items():
                if r['group'] != g or 'event_share' not in r:
                    continue
                share = r['event_share']
                verdict = 'cannot judge (no tip)' if share is None else ('events' if r['events'] else 'slot totals')
                sizes = ', '.join(f'{x:g} mm x{n}' for x, n in r['tip_sizes'])
                sil = r['silences_over_h']
                rows.append(f'| {sid} | {s["name"]} | {m} | {verdict} | {"-" if share is None else f"{share:.2f}"} | '
                            f'{_fmt_s(r["heartbeat_s"])} | {sizes or "-"} | {sil["1"]} | {sil["2"]} | {sil["3"]} |')
        if rows:
            n_ev = sum('| events |' in x for x in rows)
            out += ['', f'## Event logging: {g} ({n_ev} of {len(rows)} sites log each tip)', '',
                    f'A site logs events when more than {EVENT_SHARE_FLAG} of its wet readings sit at a spacing that '
                    'is not a whole multiple of its modal spacing. Such a series is summed with `logging: events` and '
                    'a `max_gap` chosen from the silences (README, "events=True").', '',
                    '| SiteID | name | measurement | logs | share off spacing | heartbeat | tips | silences > 1 h | '
                    '> 2 h | > 3 h |', '|---|---|---|---|---|---|---|---|---|---|', *rows]  # fmt: skip
    return out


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
            for m, r in mine.items():  # values for checking units on a map (QGIS over a topo layer)
                key = m.lower().replace(' ', '_')
                props |= {f'{key}_median': r['median'], f'{key}_min': r['min'], f'{key}_max': r['max']}
                if r.get('factor', 1.0) != 1.0:
                    props[f'{key}_factor'] = r['factor']
                if 'events' in r:
                    props[f'{key}_events'] = r['events']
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
    p.add_argument('--groups', help='JSON: {"name": [[measurement, ...], "mean"|"point"|"sum"], ...}')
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
