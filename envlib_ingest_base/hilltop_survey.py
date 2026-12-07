"""What a Hilltop server logs: every measurement, its sites, licences, activity and logging interval.

Run once per council before planning its ingest. It answers "which variables could this council's datasets
carry, and at what interval?", the question the site assessment (``hilltop_assess``) then answers in detail
for the variables chosen.

Requests: one SiteList for every site, one MeasurementList per site (each lists all of the site's
measurements, with ``From``/``To``), then, for each continuous measurement, a short raw sample at up to
``sample_sites`` of its active sites, for the logging interval. Read-only and sequential. The
MeasurementLists are saved as they arrive, so an interrupted survey resumes where it stopped; a stored list
is reused by every later run, so delete the store (``measurement-lists.json``) for a fresh survey.

**Named measurements.** With ``measurements``, the sites are those the server lists for any of the named
measurements (one SiteList each), and only they get a MeasurementList. For a server whose site list is mostly
sites of no interest (MDC lists 4,491 sites, most of them water meters). Every measurement those sites carry
is still reported, but one not named is counted only at the sites of the named ones.

A measurement counts as **continuous** when its datasource is a ``SimpleTimeSeries`` (not a check series)
with ``Instant`` or ``Incremental`` interpolation; everything else (laboratory results, gaugings, check
readings) is summarised only by count. A site is **active** when the measurement's ``To`` lies within
``active_days`` of ``as_of``.

Usage::

    python -m envlib_ingest_base.hilltop_survey --base-url http://hilltop.gdc.govt.nz/ --hts data.hts --out survey/
"""

from __future__ import annotations

import argparse
import collections
import json
import logging
import pathlib
import time

import numpy as np
import pandas as pd

from envlib_ingest_base import hilltop

logger = logging.getLogger(__name__)

CONTINUOUS_INTERPOLATION = ('Instant', 'Incremental')
SITE_FIELDS = ('SiteID', 'DataLicense', 'RecordingAuthority1')
STOP_AFTER_FAILURES = 5  # consecutive failed sites; a dead server costs hilltop-py over a minute each


def _is_continuous(row) -> bool:
    return (row.get('DataType') == 'SimpleTimeSeries' and row.get('TSType') != 'CheckSeries'
            and row.get('Interpolation') in CONTINUOUS_INTERPOLATION)  # fmt: skip


def _text(v):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else str(v)


def _measurement_rows(src, site_name) -> list:
    """A site's MeasurementList rows. hilltop-py answers a server error with an empty list, so an empty
    list is treated as a failure: it is never stored as "this site has no measurements", and the next
    run asks again."""
    ml = src.ht.get_measurement_list(site_name)
    if ml.empty:
        msg = f'empty MeasurementList for {site_name!r} (a server error, or a site with no measurements)'
        raise ValueError(msg)
    keep = ('MeasurementName', 'DataType', 'TSType', 'Interpolation', 'Units', 'From', 'To')
    return [{k: _text(r.get(k)) for k in keep} for r in ml.to_dict('records')]


def _modal_interval_s(times) -> float | None:
    t = np.asarray(times).astype('datetime64[s]').astype('int64')
    if t.size < 3:  # noqa: PLR2004 - two gaps make a mode worth reporting
        return None
    d, n = np.unique(np.diff(np.sort(t)), return_counts=True)
    return float(d[np.argmax(n)])


def _save(store, mls) -> None:
    """The MeasurementList store, written atomically (an interrupted write never leaves half a file)."""
    data = json.dumps(mls, ensure_ascii=False).encode('utf-8')
    hilltop._atomic_write(store, lambda f: f.write(data))


def _site_list(src, measurement=None) -> dict:
    """``{SiteName: {SiteID, DataLicense, RecordingAuthority1}}`` from one SiteList, of every site or of those
    serving ``measurement``."""
    sl = src.ht.get_site_list(location='LatLong', measurement=measurement, site_parameters=list(SITE_FIELDS),
                              convert=False)  # fmt: skip
    return {r['SiteName']: {k: _text(r.get(k)) for k in SITE_FIELDS} for r in sl.to_dict('records')}


def survey(src: hilltop.HilltopSource, work_dir, *, active_days=30, sample_sites=3, sample_hours=24, as_of=None,
           pause=0.0, measurements=None) -> dict:  # fmt: skip
    """Survey the server behind ``src``; ``work_dir`` holds the resumable MeasurementList store. Returns the
    survey as a dict (``write`` saves it as Markdown and JSON). ``measurements`` limits the sites to those
    serving any of the named measurements (the module docstring)."""
    work = pathlib.Path(work_dir).expanduser()
    work.mkdir(parents=True, exist_ok=True)
    as_of = pd.Timestamp(np.datetime64('now', 's') if as_of is None else as_of)
    if measurements:
        sites = {}
        for m in measurements:
            sites |= _site_list(src, m)
    else:
        sites = _site_list(src)
    store = work / 'measurement-lists.json'
    mls = json.loads(store.read_text(encoding='utf-8')) if store.exists() else {}
    todo = [s for s in sites if s not in mls]
    logger.info('%d sites, %d MeasurementLists stored, %d to fetch', len(sites), len(mls), len(todo))
    failures = 0
    for i, name in enumerate(todo):
        try:
            mls[name] = _measurement_rows(src, name)
            failures = 0
        except Exception as e:  # reported per site; a run of failures stops the survey
            failures += 1
            logger.warning('MeasurementList failed for %r: %s', name, e)
            if failures >= STOP_AFTER_FAILURES:
                _save(store, mls)
                msg = f'{failures} sites failed in a row; stopped (resume by running again)'
                raise RuntimeError(msg) from e
        if (i + 1) % 50 == 0:
            _save(store, mls)
            logger.info('%d of %d MeasurementLists', i + 1, len(todo))
        time.sleep(pause)
    _save(store, mls)

    cutoff = as_of - pd.Timedelta(days=active_days)

    def _new():
        return {
            'sites': [],
            'active': [],
            'licences': collections.Counter(),
            'authorities': collections.Counter(),
            'units': collections.Counter(),
            'interpolation': collections.Counter(),
            'datatype': collections.Counter(),
            'continuous': False,
            'first': None,
        }

    agg = collections.defaultdict(_new)
    for name, rows in mls.items():
        if name not in sites:  # stored by an earlier run with other measurements, or gone from the server
            continue
        meta = sites[name]
        for r in rows:
            m = r['MeasurementName']
            if not m:
                continue
            a = agg[m]
            a['sites'].append(name)
            a['licences'][meta.get('DataLicense') or '(none)'] += 1
            a['authorities'][meta.get('RecordingAuthority1') or '(none)'] += 1
            a['units'][r['Units'] or '(none)'] += 1
            a['interpolation'][r['Interpolation'] or '(none)'] += 1
            a['datatype'][r['DataType'] or '(none)'] += 1
            a['continuous'] |= _is_continuous(r)
            if r['From'] and (a['first'] is None or r['From'] < a['first']):
                a['first'] = r['From']
            if r['To'] and pd.Timestamp(r['To']) >= cutoff:
                a['active'].append((r['To'], name))

    out = {}
    for m, a in agg.items():
        entry = {'sites': len(a['sites']), 'active': len(a['active']), 'continuous': a['continuous'],
                 'licences': dict(a['licences']), 'authorities': dict(a['authorities']), 'units': dict(a['units']),
                 'interpolation': dict(a['interpolation']),
                 'datatype': dict(a['datatype']), 'first': a['first'], 'sampled_intervals_s': {}}  # fmt: skip
        if a['continuous'] and a['active']:
            for to, name in sorted(a['active'], reverse=True)[:sample_sites]:  # the most recently reporting
                end = pd.Timestamp(to)
                try:
                    df = src.ht.get_data(name, m, from_date=str(end - pd.Timedelta(hours=sample_hours)),
                                         to_date=str(end), raise_errors=True)  # fmt: skip
                    entry['sampled_intervals_s'][name] = _modal_interval_s(df['Time']) if not df.empty else None
                except Exception as e:  # a failed sample is reported, never fatal
                    # an empty window is no data, not an error (GDC's wording, as hilltop.NO_DATA)
                    no_data = hilltop.NO_DATA.fullmatch(str(e).strip())
                    entry['sampled_intervals_s'][name] = None if no_data else f'error: {e}'
                time.sleep(pause)
        out[m] = entry
    unread = sorted(s for s in sites if s not in mls)
    return {'server': src.server, 'base_url': src.base_url, 'hts': src.hts, 'as_of': str(as_of),
            'active_days': active_days, 'site_measurements': list(measurements or []), 'n_sites': len(sites),
            'unread_sites': unread, 'measurements': out}  # fmt: skip


def _fmt_s(s):
    if not isinstance(s, (int, float)):
        return '?' if s is None else 'error'
    for unit, n in (('d', 86400), ('h', 3600), ('min', 60)):
        if s >= n and s % n == 0:
            return f'{int(s // n)} {unit}'
    return f'{s:g} s'


def _top(counter: dict, n=3) -> str:
    items = sorted(counter.items(), key=lambda kv: -kv[1])
    s = ', '.join(f'{k} ({v})' for k, v in items[:n])
    return s + (f', +{len(items) - n} more' if len(items) > n else '')


def to_markdown(sv: dict) -> str:
    ms = sv['measurements']
    cont = sorted((m for m, e in ms.items() if e['continuous']), key=lambda m: (-ms[m]['active'], -ms[m]['sites'], m))
    lines = [f'# Hilltop survey: {sv["server"]}', '',
             f'As of {sv["as_of"][:19]}. {sv["n_sites"]} sites, {len(ms)} measurement names, {len(cont)} of them '
             f'continuous (a `SimpleTimeSeries` with `Instant` or `Incremental` interpolation). A site is active '
             f'when its last reading is within {sv["active_days"]} days. Intervals are the modal spacing over a short '
             f'sample at the most recently reporting sites.'
             + (f' Only the sites serving {", ".join(sv["site_measurements"])} were surveyed, so any other '
                f'measurement is counted only at those sites.' if sv.get('site_measurements') else '')
             + (f' **{len(sv["unread_sites"])} sites have no MeasurementList yet** (a failure or an empty list; '
                f'run again to retry): {", ".join(sv["unread_sites"][:10])}.' if sv['unread_sites'] else ''), '',
             '## Continuous measurements', '',
             '| measurement | sites | active | licences | recording authorities | units | interpolation | first '
             '| sampled intervals |',
             '|---|---|---|---|---|---|---|---|---|']  # fmt: skip
    for m in cont:
        e = ms[m]
        iv = '; '.join(sorted({_fmt_s(x) for x in e['sampled_intervals_s'].values()})) or '-'
        lines.append(f'| {m} | {e["sites"]} | {e["active"]} | {_top(e["licences"], 2)} | '
                     f'{_top(e.get("authorities", {}), 3)} | {_top(e["units"], 2)} | '
                     f'{_top(e["interpolation"], 2)} | {(e["first"] or "-")[:10]} | {iv} |')  # fmt: skip
    other = len(ms) - len(cont)
    lines += ['', '## Other measurements', '', f'{other} names that are not continuous series (laboratory results, '
              'gaugings, check readings and similar) are listed in the JSON with their site counts.']  # fmt: skip
    return '\n'.join(lines) + '\n'


def write(sv: dict, out_dir) -> dict:
    """Write ``survey.md`` and ``survey.json``; return their paths."""
    out = pathlib.Path(out_dir).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    paths = {'md': out / 'survey.md', 'json': out / 'survey.json'}
    paths['md'].write_text(to_markdown(sv), encoding='utf-8')
    paths['json'].write_text(json.dumps(sv, indent=1, ensure_ascii=False), encoding='utf-8')
    return paths


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description='Survey what a Hilltop server logs.')
    p.add_argument('--base-url', required=True)
    p.add_argument('--hts', required=True)
    p.add_argument('--out', required=True, help='output directory (also holds the resumable MeasurementList store)')
    p.add_argument('--utc-offset', default='+12:00')
    p.add_argument('--active-days', type=int, default=30)
    p.add_argument('--sample-sites', type=int, default=3)
    p.add_argument('--sample-hours', type=int, default=24)
    p.add_argument('--pause', type=float, default=0.2, help='seconds between requests (default 0.2)')
    p.add_argument('--measurement', action='append', dest='measurements',
                   help='survey only the sites serving this measurement (repeatable; default: every site)')
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', datefmt='%H:%M:%S')
    src = hilltop.HilltopSource(args.base_url, args.hts, utc_offset=args.utc_offset)
    sv = survey(src, args.out, active_days=args.active_days, sample_sites=args.sample_sites,
                sample_hours=args.sample_hours, pause=args.pause, measurements=args.measurements)  # fmt: skip
    for path in write(sv, args.out).values():
        print(path)  # noqa: T201 - the CLI's output


if __name__ == '__main__':
    main()
