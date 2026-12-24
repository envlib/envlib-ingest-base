"""What a Hilltop server logs: every measurement, its sites, licences, activity and logging interval.

Run once per council before planning its ingest. It answers "which variables could this council's datasets
carry, and at what interval?", the question the site assessment (``hilltop_assess``) then answers in detail
for the variables chosen.

Requests: one SiteList for every site, one MeasurementList per site (each lists all of the site's
measurements, with ``From``/``To``), then, for each continuous measurement, a short raw sample at up to
``sample_sites`` of its active sites, for the logging interval. Read-only and sequential. The
MeasurementLists are saved as they arrive, so an interrupted survey resumes where it stopped; a stored list
is reused by every later run, so delete the store (``measurement-lists.json``) for a fresh survey. A store from
before 0.17.0 lacks every series whose type hilltop-py did not know. hilltop-py logs a warning for a series it cannot
read; the report does not repeat it, so read the run's log.

**Named measurements.** With ``measurements``, the sites are those the server lists for any of the named
measurements (one SiteList each), and only they get a MeasurementList. For a server whose site list is mostly
sites of no interest (MDC lists 4,491 sites, most of them water meters). Every measurement those sites carry
is still reported, but one not named is counted only at the sites of the named ones.

A measurement counts as **continuous** when its datasource is a standard series with ``Instant`` or
``Incremental`` interpolation, of any type but the laboratory, gauging and meter ones (``NOT_CONTINUOUS``);
everything else (laboratory results, gaugings, check readings, histograms) is summarised only by count. A site is
**active** when the measurement's ``To`` lies within ``active_days`` of ``as_of``.

**Stop rule** (0.12.0): a server error (an ``<Error>`` reply, read through ``hilltoppy.web_service``) or a failed
request counts; ``STOP_AFTER_FAILURES`` in a row stop the survey. An empty MeasurementList is an answer, listed as
unconfirmed and asked again next run.

**What the samples also say** (0.12.0): each sampled site's newest stamp against now on the server's clock
(``newest_lag_min``), and for rain whether the gauge logs each tip as an event (``intervals.event_share``; a dry
sample cannot be judged). **The clock** (``clock_check``): one finely logging site's raw readings across the last two
New Zealand daylight-saving changes, which show whether the server keeps a fixed offset.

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
from hilltoppy import web_service

from envlib_ingest_base import hilltop
from envlib_ingest_base.intervals import EVENT_SHARE_FLAG, event_share

logger = logging.getLogger(__name__)

CONTINUOUS_INTERPOLATION = ('Instant', 'Incremental')
# The types known not to be continuous series. Any other type counts, a type never seen before included: a survey that
# listed the types it accepts would hide the ones nobody thought of (0.17.0)
NOT_CONTINUOUS = ('WQData', 'WQSample', 'GaugingResults', 'MeterReading')
SITE_FIELDS = ('SiteID', 'DataLicense', 'RecordingAuthority1')
STOP_AFTER_FAILURES = 5  # consecutive failed sites; a dead server costs hilltop-py over a minute each


def _is_continuous(row) -> bool:
    return (row.get('TSType') in hilltop.STANDARD_TSTYPES and row.get('DataType') not in NOT_CONTINUOUS
            and row.get('Interpolation') in CONTINUOUS_INTERPOLATION)  # fmt: skip


def _text(v):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else str(v)


def _raise_for_status(response, *_args, **_kwargs):
    """hilltop-py never checks the HTTP status, so an HTML error page (a 503, a 401) would parse as an empty list;
    raised here, it counts toward the stop rule (code review mdc-gaps-code-1, finding 9)."""
    response.raise_for_status()
    return response


def _measurement_rows(src, site_name) -> list | None:
    """A site's MeasurementList rows, or None for an empty list.

    Read through ``hilltoppy.web_service.measurement_list``, which raises on a server ``<Error>`` (the
    ``Hilltop`` class answers one with an empty list): an error is a failure and counts toward the stop rule.
    An empty list is a site the server answered for with nothing hilltop-py can read (MDC's water meters serve a
    ``<NoData />`` datasource): it is not stored, so the next run asks again, and does not count toward the stop
    (review mdc-gaps-plan-1, finding 5)."""
    kw = dict(src.requests_kwargs)
    hooks = dict(kw.pop('hooks', None) or {})
    prior = hooks.get('response')
    hooks['response'] = ([prior] if callable(prior) else list(prior or [])) + [_raise_for_status]
    ml = src._call(web_service.measurement_list, src.base_url, src.hts, site_name, timeout=src.timeout, hooks=hooks,
                   **kw)  # fmt: skip
    if ml.empty:
        return None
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
    sl = src._call(src.ht.get_site_list, location='LatLong', measurement=measurement,
                   site_parameters=list(SITE_FIELDS), convert=False)  # fmt: skip
    return {r['SiteName']: {k: _text(r.get(k)) for k in SITE_FIELDS} for r in sl.to_dict('records')}


def survey(src: hilltop.HilltopSource, work_dir, *, active_days=30, sample_sites=3, sample_hours=24, as_of=None,
           pause=0.0, measurements=None) -> dict:  # fmt: skip
    """Survey the server behind ``src``; ``work_dir`` holds the resumable MeasurementList store. Returns the
    survey as a dict (``write`` saves it as Markdown and JSON). ``measurements`` limits the sites to those
    serving any of the named measurements (the module docstring)."""
    work = pathlib.Path(work_dir).expanduser()
    work.mkdir(parents=True, exist_ok=True)
    fixed = as_of is not None
    as_of = pd.Timestamp(np.datetime64('now', 's') if as_of is None else as_of)

    def clock():  # the time a list is read (``as_of`` when given, so a test is reproducible)
        return as_of if fixed else pd.Timestamp(np.datetime64('now', 's'))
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
    unconfirmed = []
    fetched_at = {}  # server-local clock when each list was read this run (the lag needs a fresh list)
    for i, name in enumerate(todo):
        try:
            rows = _measurement_rows(src, name)
            if rows is None:  # an answer, but neither a failure nor a success: it neither counts nor resets
                unconfirmed.append(name)
            else:
                failures = 0
                mls[name] = rows
                fetched_at[name] = clock() + pd.Timedelta(src._offset)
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
            incremental = 'Incremental' in a['interpolation']
            entry['newest_lag_min'] = {}
            if incremental:
                entry['sampled_event_share'] = {}
            for to, name in sorted(a['active'], reverse=True)[:sample_sites]:  # the most recently reporting
                end = pd.Timestamp(to)
                # the newest stamp against the server's clock when its list was read this run: a few minutes behind
                # for a fixed offset; a server on daylight time in summer sits about an hour ahead (a negative lag).
                # A list stored by an earlier run gives no lag (its `To` is as old as the store; code review
                # mdc-gaps-code-1, finding 10)
                if name in fetched_at:
                    entry['newest_lag_min'][name] = round((fetched_at[name] - end).total_seconds() / 60, 1)
                try:
                    df = src._call(src.ht.get_data, name, m, from_date=str(end - pd.Timedelta(hours=sample_hours)),
                                   to_date=str(end), raise_errors=True)  # fmt: skip
                    entry['sampled_intervals_s'][name] = _modal_interval_s(df['Time']) if not df.empty else None
                    if incremental:  # tips logged as events, or slot totals; None for a dry sample (cannot judge)
                        entry['sampled_event_share'][name] = None if df.empty else event_share(
                            df['Time'].to_numpy(), pd.to_numeric(df['Value'], errors='coerce').to_numpy())  # fmt: skip
                except Exception as e:  # a failed sample is reported, never fatal
                    # an empty window is no data, not an error (GDC's wording, as hilltop.NO_DATA)
                    no_data = hilltop.NO_DATA.fullmatch(str(e).strip())
                    entry['sampled_intervals_s'][name] = None if no_data else f'error: {e}'
                time.sleep(pause)
        out[m] = entry
    unread = sorted(s for s in sites if s not in mls and s not in unconfirmed)
    return {'server': src.server, 'base_url': src.base_url, 'hts': src.hts, 'as_of': str(as_of),
            'active_days': active_days, 'site_measurements': list(measurements or []), 'n_sites': len(sites),
            'unread_sites': unread, 'unconfirmed_sites': sorted(unconfirmed), 'measurements': out,
            'clock': clock_check(src, agg, out, as_of, pause=pause)}  # fmt: skip


# --- the clock ------------------------------------------------------------------------------------------------

CLOCK_WINDOW_H = 3  # hours either side of a daylight-saving change
CLOCK_MIN_READINGS = 12
CLOCK_TRIES = 3  # active sites tried for windows with data at both changes
CLOCK_MEASUREMENTS = 1  # measurements with a finely sampled site that are tried (each up to CLOCK_TRIES sites)


def nz_dst_changes(as_of_local, n=2) -> list:
    """The last ``n`` New Zealand daylight-saving changes before ``as_of_local``, as ``(kind, NZST stamp)``: daylight
    time starts at 02:00 NZST on the last Sunday of September and ends at 03:00 NZDT (02:00 NZST) on the first
    Sunday of April."""
    out = []
    for y in range(as_of_local.year, as_of_local.year - 3, -1):
        sep30, apr1 = pd.Timestamp(y, 9, 30), pd.Timestamp(y, 4, 1)
        out.append(('start', sep30 - pd.Timedelta(days=(sep30.day_of_week - 6) % 7) + pd.Timedelta(hours=2)))
        out.append(('end', apr1 + pd.Timedelta(days=(6 - apr1.day_of_week) % 7) + pd.Timedelta(hours=2)))
    return sorted((c for c in out if c[1] < as_of_local), key=lambda c: c[1], reverse=True)[:n]


def _clock_window(src, site, m, at) -> dict:
    """One raw GetData request (as served: not sorted, not deduplicated) of ``CLOCK_WINDOW_H`` hours either side of
    a change, judged: 'repeat' (a stamp not after the one before: an hour served twice), 'hole' (a gap at least
    50 min longer than the modal spacing: an hour skipped), 'continuous', or 'not testable' (too few readings)."""
    h = pd.Timedelta(hours=CLOCK_WINDOW_H)
    try:
        df = src._call(src.ht.get_data, site, m, from_date=str(at - h), to_date=str(at + h), raise_errors=True)
    except Exception as e:  # no data in the window (or an error): this site cannot show the change
        return {'at': str(at), 'n': 0, 'verdict': 'not testable', 'error': str(e)[:120]}
    t = df['Time'].to_numpy().astype('datetime64[s]').astype('int64') if not df.empty else np.empty(0, 'int64')
    if t.size < CLOCK_MIN_READINGS:
        return {'at': str(at), 'n': int(t.size), 'verdict': 'not testable'}
    d = np.diff(t)
    pos = d[d > 0]
    vals, counts = np.unique(pos, return_counts=True)
    modal = int(vals[np.argmax(counts)]) if pos.size else 0
    repeats, max_gap = int((d <= 0).sum()), int(d.max())
    verdict = 'repeat' if repeats else ('hole' if max_gap >= modal + 3000 else 'continuous')
    return {'at': str(at), 'n': int(t.size), 'modal_s': modal, 'max_gap_s': max_gap, 'repeats': repeats,
            'verdict': verdict}  # fmt: skip


def clock_check(src, agg, out, as_of, *, pause=0.0) -> dict:
    """Whether the server keeps a fixed offset (NZST all year, as GDC and MDC do) or follows daylight saving: the
    raw readings of one finely logging active site across the last two daylight-saving changes. A fixed-offset
    server shows continuous stamps; one on daylight time skips an hour when it starts and repeats one when it ends.
    The verdict is 'fixed offset' only when both windows are continuous, and otherwise 'check the windows': an
    outage, a repeated stamp or logging on change looks the same, so a person reads them. The newest stamps' lag
    (``newest_lag_min`` per measurement) is the other half of the check. New Zealand rules only (``utc_offset``
    +12:00); 'not testable' when no site has fine data at both changes."""
    if src.utc_offset != '+12:00':
        return {'verdict': 'not testable', 'reason': f'New Zealand rules only (utc_offset {src.utc_offset})'}
    as_local = as_of + pd.Timedelta(src._offset)
    changes = nz_dst_changes(as_local)
    inst = [m for m, a in agg.items() if 'Instant' in a['interpolation'] and a['active']]
    inst.sort(key=lambda m: -len(agg[m]['active']))
    # the measurement with the most active sites first; one sampled at no fine interval is passed over without a
    # request (GWRC's was a derived daily mean, and 0.12.0 stopped there: 'not testable'), up to CLOCK_MEASUREMENTS
    # measurements that have a finely sampled site
    tried = 0
    for m in inst:
        fine = [n for n, s in out[m]['sampled_intervals_s'].items() if isinstance(s, float) and s <= 900]  # noqa: PLR2004
        if not fine:
            continue
        tried += 1
        if tried > CLOCK_MEASUREMENTS:
            break
        for site in fine[:CLOCK_TRIES]:
            windows = []
            for kind, at in changes:
                windows.append({'change': kind} | _clock_window(src, site, m, at))
                time.sleep(pause)
            if all(w['verdict'] != 'not testable' for w in windows):
                # 'fixed offset' only when both windows are continuous; anything else is for a person to read (an
                # outage, a repeated stamp or logging on change looks like a clock change: code review
                # mdc-gaps-code-1, finding 11)
                fixed = all(w['verdict'] == 'continuous' for w in windows)
                return {'verdict': 'fixed offset' if fixed else 'check the windows', 'site': site, 'measurement': m,
                        'windows': windows}  # fmt: skip
    return {'verdict': 'not testable', 'reason': 'no finely logging active site with readings at both changes'}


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
             f'continuous (a standard series with `Instant` or `Incremental` interpolation). A site is active '
             f'when its last reading is within {sv["active_days"]} days. Intervals are the modal spacing over a short '
             f'sample at the most recently reporting sites.'
             + (f' Only the sites serving {", ".join(sv["site_measurements"])} were surveyed, so any other '
                f'measurement is counted only at those sites.' if sv.get('site_measurements') else '')
             + (f' **{len(sv["unread_sites"])} sites have no MeasurementList yet** (a server error; run again to '
                f'retry): {", ".join(sv["unread_sites"][:10])}.' if sv['unread_sites'] else '')
             + (f' {len(sv.get("unconfirmed_sites", []))} sites answered with an empty MeasurementList (nothing '
                'hilltop-py can read; not stored, asked again next run).' if sv.get('unconfirmed_sites') else ''), '',
             '## Continuous measurements', '',
             '| measurement | sites | active | licences | recording authorities | units | interpolation | first '
             '| sampled intervals | newest stamp behind the server clock | logs tips as events |',
             '|---|---|---|---|---|---|---|---|---|---|---|']  # fmt: skip
    for m in cont:
        e = ms[m]
        iv = '; '.join(sorted({_fmt_s(x) for x in e['sampled_intervals_s'].values()})) or '-'
        lag = ', '.join(f'{x:g} min' for x in sorted(set(e.get('newest_lag_min', {}).values()))[:3]) or '-'
        ev = '-'
        if 'sampled_event_share' in e:
            shares = [x for x in e['sampled_event_share'].values() if x is not None]
            ev = ('cannot judge (dry samples)' if not shares else
                  f'{"yes" if max(shares) > EVENT_SHARE_FLAG else "no"} ({", ".join(f"{x:.2f}" for x in shares)})')
        lines.append(f'| {m} | {e["sites"]} | {e["active"]} | {_top(e["licences"], 2)} | '
                     f'{_top(e.get("authorities", {}), 3)} | {_top(e["units"], 2)} | '
                     f'{_top(e["interpolation"], 2)} | {(e["first"] or "-")[:10]} | {iv} | {lag} | {ev} |')  # fmt: skip
    lines += _clock_markdown(sv.get('clock'))
    other = len(ms) - len(cont)
    lines += ['', '## Other measurements', '', f'{other} names that are not continuous series (laboratory results, '
              'gaugings, check readings, histograms and similar) are listed in the JSON with their site '
              'counts.']  # fmt: skip
    return '\n'.join(lines) + '\n'


def _clock_markdown(c) -> list:
    if not c:
        return []
    lines = ['', '## Clock', '']
    if c['verdict'] == 'not testable':
        return [*lines, f'Not testable: {c["reason"]}.']
    lines.append(f'**{c["verdict"]}**, from the raw readings of {c["site"]} ({c["measurement"]}) across the last '
                 'two daylight-saving changes. A fixed-offset server shows continuous stamps; one on daylight time '
                 'skips an hour when daylight time starts and repeats one when it ends. An outage, a repeated stamp or '
                 'logging on change can look the same, so any window that is not continuous is for a person to read:')
    lines += ['', '| change | at (server time) | readings | modal spacing | longest gap | repeats | verdict |',
              '|---|---|---|---|---|---|---|']  # fmt: skip
    for w in c['windows']:
        lines.append(f'| {w["change"]} | {w["at"][:16]} | {w["n"]} | {_fmt_s(w.get("modal_s"))} | '
                     f'{_fmt_s(w.get("max_gap_s"))} | {w.get("repeats", "-")} | {w["verdict"]} |')  # fmt: skip
    return lines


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
