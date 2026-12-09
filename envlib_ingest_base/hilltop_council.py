"""A Hilltop council's repo as config: its datasets, and the commands around the runner.

A council repo holds ``config.py`` (the server, the site rule, the series, the datasets, the runner's windows),
``ingest.py`` (``runner.main``) and ``stations.py`` (generated here). This module holds what every council repo used
to copy (GDC's and MDC's ``cache.py``, ``assess.py`` and ``make_stations.py``; plan mdc-gaps-plan-1, step 5):

- ``datasets(...)``: a council's ``DATASETS`` (flow, stage and rain hourly, and the subhourly ones it chose), with
  GDC's metadata, descriptions and encodings. The identity fields are hashed into the dataset ids, so its output is
  pinned by fixtures of GDC's and MDC's definitions (``tests/test_hilltop_council.py``).
- ``python -m envlib_ingest_base.hilltop_council <command> --config config.py``:

  - ``cache [--estimate] (--days N | --whole) [--sites A,B]``: fill the raw cache (read-only, sequential,
    resumable; ``--estimate`` first), choosing sites with the adapter's own ``stations()``;
  - ``assess [--important FILE] [--out DIR]``: the site assessment (``hilltop_assess``), with the groups and
    statistics from config's datasets, the site rule and the unit factors;
  - ``stations [--out FILE]``: ``stations.py`` from the assessment: ``SLOTS``, the subhourly tables and
    ``HISTORY_START`` (the first whole UTC day of the raw cache).

  When the config's directory has no ``stations.py`` yet, an empty one is written first, so a new council's
  ``config.py`` (which imports it) loads.

The config module provides ``BASE_URL``, ``HTS``, ``UTC_OFFSET``, ``SERIES``, ``usable`` (for example
``hilltop.site_rule(...)``), ``CACHE_DIR`` and ``DATASETS``.
"""

from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import logging
import pathlib
import sys
import time

import numpy as np
import pandas as pd
from envlib.vocabularies import frequency_entry

from envlib_ingest_base import hilltop, hilltop_assess

logger = logging.getLogger(__name__)

# --- the datasets ---------------------------------------------------------------------------------------------

# Encoding = QC bounds (envlib ruling): blunt NZ-wide plausibility limits, ECan's and GDC's. Values outside them are
# stored as missing; fixed when a dataset is created. A council overrides one where its data needs it (MDC's stage
# top is 100 m: its levels are on the NZVD2016 datum).
ENCODINGS = {
    # above NZ's all-time record flow (Buller, 12,700 m3/s, 1926); per-station checks belong to a QC product
    'streamflow': {'precision': 4, 'min_value': 0.0, 'max_value': 20000.0},
    # stage is datum-relative, so negatives are real; -5 still rejects the -9.99/-99/-999 sentinel band
    'gage_height': {'precision': 3, 'min_value': -5.0, 'max_value': 55.0},
    'precipitation': {'precision': 1, 'min_value': 0.0, 'max_value': 1000.0},
}
LWE = 'lwe_thickness_of_precipitation_amount'  # a depth in mm (the auto-derived name is kg m-2)
VARIABLES = ('streamflow', 'gage_height', 'precipitation')
SERIES_OF = {'streamflow': 'flow', 'gage_height': 'stage', 'precipitation': 'rain'}
_KIND = {  # (feature, statistic, units, standard_name, dataset key part, member key part)
    'streamflow': ('waterway', 'mean', 'm^3/s', None, 'streamflow', 'streamflow'),
    'gage_height': ('waterway', 'mean', 'm', None, 'gage_height', 'gage-height'),
    'precipitation': ('atmosphere', 'sum', 'mm', LWE, 'precipitation', 'precipitation'),
}


def table_name(series_key, interval) -> str:
    """The name of a series' subhourly station table in ``stations.py`` (GDC's ``FLOW_10MIN``)."""
    return f'{series_key.upper()}_{interval.upper()}'


def datasets(*, owner, abbrev, council, region, attribution, interval=None, subhourly=(), stations=None,
             encodings=None) -> dict:  # fmt: skip
    """A Hilltop council's ``DATASETS``: hourly flow and stage (time-weighted means) and rain (totals) at every usable
    site, plus a dataset at ``interval`` for each variable in ``subhourly``, holding the stations of its table in
    ``stations`` (``table_name``; a table not there yet is empty). Metadata as GDC's: ``owner``, CC-BY-4.0,
    ``preliminary``, the revision policy in every description. ``encodings`` overrides ``ENCODINGS`` per variable.

    ``council``/``abbrev``/``region`` (``'Gisborne District Council'``, ``'GDC'``, ``'Tairawhiti'``) only fill the
    descriptions and the revision text; the identity fields come from ``owner`` and the dataset's kind."""
    for k, e in (encodings or {}).items():  # fixed at create, so a slip is permanent (code review mdc-gaps-code-1)
        if k not in VARIABLES:
            msg = f'encodings key {k!r} is not one of {VARIABLES} (the series key for stage is not its variable)'
            raise ValueError(msg)
        if set(e) != {'precision', 'min_value', 'max_value'}:
            msg = f'encodings[{k!r}] needs exactly precision, min_value and max_value, got {sorted(e)}'
            raise ValueError(msg)
    enc = ENCODINGS | (encodings or {})
    revisions = (
        f'Values are as served by {abbrev} within 7 days of each reading; later revisions by the council are '
        f'not followed, and a reading {abbrev} deletes is not removed. Each value carries the worst NEMS '
        f'quality code of the readings it was computed from (0 means not yet processed by {abbrev}).'
    )
    text = {
        'streamflow': f'River discharge at {council} ({abbrev}) gauging sites, {region}, New Zealand (rated flow).',
        'gage_height': (
            f'River and stream water level (stage) at {abbrev} sites, {region}, New Zealand, relative to each site '
            'datum.'
        ),
        'precipitation': f'Precipitation at {abbrev} rain gauges, {region}, New Zealand (tipping-bucket totals).',
    }
    unknown = sorted(set(subhourly) - set(VARIABLES))
    if unknown or (subhourly and interval is None):
        msg = f'subhourly {sorted(subhourly)} needs an interval and variables from {VARIABLES}'
        raise ValueError(msg)

    def one(variable, freq, description, table):
        feature, stat, units, std, _k, _m = _KIND[variable]
        meta = {
            'feature': feature,
            'variable': variable,
            'method': 'sensor_recording',
            'product_code': None,
            'processing_level': 'preliminary',
            'owner': owner,
            'aggregation_statistic': stat,
            'frequency_interval': freq,
            'utc_offset': '+00:00',
            'spatial_resolution': 'point',
            'version': '1',
            'license': 'CC-BY-4.0',
            'attribution': attribution,
            'description': f'{description} {revisions}',
        }
        key = _KIND[variable][5] + ('' if table is None else f'-{freq}')
        return {'series': SERIES_OF[variable], 'metadata': meta, 'variable': variable, 'units': units,
                'standard_name': std, 'encoding': enc[variable], 'member_key': f'{owner}-{key}', 'stations': table,
                'quality_code': True}  # fmt: skip

    if stations is not None and subhourly:
        want = {table_name(SERIES_OF[v], interval) for v in subhourly}
        have = {a for a in dir(stations) if a.isupper() and isinstance(getattr(stations, a), dict)} - {'SLOTS'}
        if want - have and have - want:  # tables under other names: an older stations.py (MDC's *_SUBHOURLY)
            msg = (f'stations.py holds tables {sorted(have - want)} but not {sorted(want - have)}: regenerate it '
                   '(delete stations.py, then `python -m envlib_ingest_base.hilltop_council stations`)')  # fmt: skip
            raise ValueError(msg)
    out = {}
    for v in VARIABLES:
        lead = 'Hourly totals.' if v == 'precipitation' else 'Hourly time-weighted mean.'
        out[_KIND[v][4]] = one(v, '1h', f'{lead} {text[v]} Outage hours are left missing.', None)
    n = None if interval is None else int(frequency_entry(interval)['seconds'] // 60)
    for v in VARIABLES:
        if v not in subhourly:
            continue
        table = getattr(stations, table_name(SERIES_OF[v], interval), None) if stations is not None else None
        if v == 'precipitation':
            lead = f'{n}-minute totals, at gauges whose logging fits {n} minutes.'
        else:
            lead = f'{n}-minute time-weighted mean, at sites logging every {n} min or finer.'
        out[f'{_KIND[v][4]}_{interval}'] = one(v, interval, f'{lead} {text[v]}', {} if table is None else table)
    return out


# --- the config ---------------------------------------------------------------------------------------------

BOOTSTRAP = '''"""Station tables: none yet. Written empty by `python -m envlib_ingest_base.hilltop_council` so that
config.py loads before the first assessment; replace it with `... hilltop_council stations --config config.py`."""

SLOTS = {}
HISTORY_START = None
'''


def load_config(path):
    """Import a council's ``config.py`` by path (its directory first on ``sys.path``, for its ``import stations``),
    writing an empty ``stations.py`` beside it first if there is none."""
    path = pathlib.Path(path).resolve()
    st = path.parent / 'stations.py'
    if not st.exists():
        st.write_text(BOOTSTRAP, encoding='utf-8')
        logger.info('wrote an empty %s (no station tables yet)', st)
    sys.path.insert(0, str(path.parent))
    try:
        sys.modules.pop('stations', None)
        spec = importlib.util.spec_from_file_location('council_config', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(str(path.parent))
    return mod


def source(config, **requests_kwargs) -> hilltop.HilltopSource:
    return hilltop.HilltopSource(config.BASE_URL, config.HTS, utc_offset=config.UTC_OFFSET, **requests_kwargs)


def make_adapter(config, **requests_kwargs) -> hilltop.HilltopAdapter:
    """The council's ``HilltopAdapter`` (what its ``ingest.py`` passes to ``runner.main``)."""
    return hilltop.HilltopAdapter(source(config, **requests_kwargs), config.SERIES, usable=config.usable,
                                  cache_dir=config.CACHE_DIR)  # fmt: skip


# --- cache ---------------------------------------------------------------------------------------------------

# measured by both plan-2 review arms (2026-12-01): raw GetData XML with quality codes, uncompressed
BYTES_PER_READING = (54, 64)
CACHE_STOP_AFTER_FAILURES = 3  # consecutive failed sites; a dead server costs hilltop-py over a minute each


class Traffic:
    """Counts every HTTP response hilltop-py receives (a requests response hook)."""

    def __init__(self):
        self.requests = 0
        self.bytes = 0

    def hook(self, response, *_args, **_kwargs):
        self.requests += 1
        self.bytes += len(response.content)
        return response


def _utc(local_ts, offset) -> np.datetime64:
    return pd.Timestamp(local_ts).to_datetime64().astype('datetime64[us]') - offset


def _pieces(rate_per_day: float, days: float) -> int:
    """The GetData requests ``HilltopSource._pieces`` makes for ``days`` at ``rate_per_day`` readings."""
    n, left, span = 0, days, hilltop.PIECE_START_DAYS
    while left > 0:
        size = min(span, left)
        n += 1
        left -= size
        got = rate_per_day * size
        if got < hilltop.PIECE_GROW_BELOW:
            span = min(span * 2, hilltop.PIECE_MAX_DAYS)
        elif got > hilltop.PIECE_SHRINK_ABOVE:
            span = max(span // 2, hilltop.PIECE_MIN_DAYS)
    return n


def cache_jobs(config, adapter, wanted=None, *, save=False):
    """Yield ``(key, series, site_id, site_row, measurement_row)`` for every usable site of each series, chosen by
    the adapter's own ``stations()`` (so the cache, the runner and the assessment use one rule, including its
    handling of SiteID problems), in SiteID order. With ``save`` each SiteList is saved beside the cache (the
    assessment reads it). A site whose measurement row is refused or in another unit is logged and skipped. A site
    whose MeasurementList request fails is logged, skipped and named again at the end (0.12.1; review gwrc-plan-1,
    finding 5); ``source.max_consecutive_failures`` failures in a row raise (the server is down)."""
    src = adapter.source
    failed, streak = [], 0
    for key, s in config.SERIES.items():
        adapter.stations(key)
        rows = adapter._rows[key]
        if save:
            hilltop.save_sites(adapter._listed[key], config.CACHE_DIR, src.server, s['measurement'])
        logger.info('%s: %d usable sites', s['measurement'], len(rows))
        for sid in sorted(rows, key=lambda x: (len(x), x)):
            if wanted and sid not in wanted:
                continue
            row = rows[sid]
            try:
                m = src.measurement(row['SiteName'], s['measurement'], variable=s['variable'], statistic=s['statistic'])
            except hilltop.SiteRefused as e:
                logger.warning('%s %s: refused: %s', key, sid, e)
                streak = 0
                continue
            except Exception as e:  # one failed request skips that site, unless the server is down
                streak += 1
                if streak >= src.max_consecutive_failures:
                    raise
                logger.warning('%s %s: the MeasurementList request failed; skipped: %s', key, sid, e)
                failed.append(f'{key} {sid}')
                continue
            streak = 0
            if m.get('Units') != s['units']:
                logger.warning('%s %s: units %r, config expects %r; refused', key, sid, m.get('Units'), s['units'])
                continue
            yield key, s, sid, row, m
    if failed:
        logger.warning('skipped after a failed MeasurementList request: %s (run the pull again for them, with --sites)',
                       ', '.join(failed))  # fmt: skip


def _window(m, offset, now, days):
    end = min(_utc(m['To'], offset), now)
    start = max(_utc(m['From'], offset), hilltop.reachable_start(now))
    if days is not None:
        start = max(start, now - np.timedelta64(int(days * 86400), 's'))
    return start, end


def cache_estimate(config, adapter, traffic, wanted, days, now) -> list:
    """The pull's cost, from a 1-day sample at the end of each series in the window. A series that ends before the
    window is listed at 0 days and not sampled (0.12.2: GWRC's dead series answer such samples with errors). A failed
    sample is logged and its series skipped; ``source.max_consecutive_failures`` in a row raise."""
    src, total_n, total_req, rows, streak = adapter.source, 0.0, 0, [], 0
    for key, _s, sid, row, m in cache_jobs(config, adapter, wanted):
        start, end = _window(m, src._offset, now, days)
        span_days = max((end - start) / np.timedelta64(1, 'D'), 0.0)
        if span_days > 0:
            try:
                t, _v, _q, _nc = src.fetch(row['SiteName'], m, end - np.timedelta64(1, 'D'), end)  # the 1-day sample
            except Exception as e:  # one failed sample skips that series, unless the server is down
                streak += 1
                if streak >= src.max_consecutive_failures:
                    raise
                logger.warning('%s %s: the sample request failed; skipped: %s', key, sid, e)
                continue
            streak = 0
        else:
            t = np.empty(0)
        rate = float(t.size)
        n = rate * span_days
        req = _pieces(rate, span_days) if span_days > 0 else 0
        total_n += n
        total_req += req
        rows.append((key, sid, row['SiteName'], round(span_days, 1), int(rate), int(n), req))
        logger.info('%s %s %s: %.1f days, %d readings/day now -> ~%d readings, %d requests', key, sid,
                    row['SiteName'], span_days, rate, n, req)  # fmt: skip
    lo, hi = (total_n * b / 1e9 for b in BYTES_PER_READING)
    kind = 'an UPPER BOUND (every day at the current logging rate)' if days is None else 'an estimate'
    print(f'\n{len(rows)} series; ~{total_n / 1e6:.1f} M readings; {lo:.2f}-{hi:.2f} GB; ~{total_req} GetData '  # noqa: T201
          f'requests (+ {len(rows)} MeasurementList, + {len(config.SERIES)} SiteList). This is {kind}.')  # fmt: skip
    print(f'The estimate itself took {traffic.requests} requests and {traffic.bytes / 1e6:.1f} MB.')  # noqa: T201
    return rows


def cache_pull(config, adapter, traffic, wanted, days, now, pause) -> dict:
    src = adapter.source
    run = {'started': str(now), 'days': days, 'sites': [], 'failed': []}
    failures = 0
    for key, _s, sid, row, m in cache_jobs(config, adapter, wanted, save=True):
        start, end = _window(m, src._offset, now, days)
        if start >= end:
            logger.info('%s %s: nothing to fetch (%s .. %s)', key, sid, start, end)
            continue
        r0, b0, t0 = traffic.requests, traffic.bytes, time.monotonic()
        try:
            man = hilltop.cache_record(src, sid, row, m, config.CACHE_DIR, start=start, end=end, now=now)
        except Exception as e:  # reported per site; a run of failures stops the pull
            failures += 1
            run['failed'].append({'series': key, 'site_id': sid, 'error': str(e)})
            logger.error('%s %s %s: FAILED: %s', key, sid, row['SiteName'], e)
            if failures >= CACHE_STOP_AFTER_FAILURES:
                logger.error('%d sites failed in a row; stopping', failures)
                break
            continue
        failures = 0
        n = sum(p['n'] for p in man['pieces'])
        entry = {'series': key, 'site_id': sid, 'site_name': row['SiteName'], 'readings_cached': n,
                 'requests': traffic.requests - r0, 'bytes': traffic.bytes - b0,
                 'seconds': round(time.monotonic() - t0, 1)}  # fmt: skip
        run['sites'].append(entry)
        logger.info('%s %s %s: %d readings cached; %d requests, %.2f MB, %.0f s', key, sid, row['SiteName'], n,
                    entry['requests'], entry['bytes'] / 1e6, entry['seconds'])  # fmt: skip
        time.sleep(pause)
    run |= {'finished': str(np.datetime64('now', 's')), 'requests': traffic.requests, 'bytes': traffic.bytes}
    stamp = str(np.datetime64('now', 's')).replace(':', '')
    out = pathlib.Path(config.CACHE_DIR).expanduser() / hilltop._slug(src.server) / f'pull-{stamp}.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(run, indent=1), encoding='utf-8')
    print(f'\n{len(run["sites"])} series cached, {len(run["failed"])} failed; {traffic.requests} requests, '  # noqa: T201
          f'{traffic.bytes / 1e9:.3f} GB. Log: {out}')  # fmt: skip
    return run


# --- assess ---------------------------------------------------------------------------------------------------


def assessment_groups(config) -> dict:
    """The assessment's groups from config's datasets: one group per statistic (the series whose datasets are means
    share one interval, flow being rated from stage), named by its series keys (``flow_stage``, ``rain``). A series
    whose datasets disagree on the statistic is refused."""
    stat = {}
    for name, cfg in config.DATASETS.items():
        s = cfg['metadata']['aggregation_statistic']
        if stat.setdefault(cfg['series'], s) != s:
            msg = f'series {cfg["series"]!r}: datasets with statistics {stat[cfg["series"]]!r} and {s!r} ({name})'
            raise ValueError(msg)
    groups = {}
    for key, s in stat.items():
        groups.setdefault(s, []).append(key)
    return {'_'.join(keys): (tuple(config.SERIES[k]['measurement'] for k in keys), s) for s, keys in groups.items()}


def assess(config, *, important=(), as_of=None, candidates=hilltop_assess.CANDIDATES) -> dict:
    """``hilltop_assess.assess`` on the council's raw cache, with config's groups, site rule, unit factors and each
    series' exclusions."""
    factors = {s['measurement']: hilltop.site_factors(s, k) for k, s in config.SERIES.items() if s.get('site_factors')}
    excluded = {s['measurement']: hilltop.site_excluded(s, k) for k, s in config.SERIES.items() if s.get('excluded')}
    return hilltop_assess.assess(config.CACHE_DIR, hilltop.server_key(config.BASE_URL, config.HTS),
                                 assessment_groups(config), important=important, as_of=as_of, candidates=candidates,
                                 usable=config.usable, factors=factors, excluded=excluded)  # fmt: skip


# --- stations -------------------------------------------------------------------------------------------------

ACTIVE_DAYS = 30


def subhourly_plan(config) -> tuple:
    """``(interval, {table_name: series_key})`` for config's subhourly datasets (one interval for all; None and
    ``{}`` when there are none)."""
    sub = {cfg['series']: cfg['metadata']['frequency_interval'] for cfg in config.DATASETS.values()
           if int(frequency_entry(cfg['metadata']['frequency_interval'])['seconds']) < 3600}  # noqa: PLR2004
    intervals = set(sub.values())
    if len(intervals) > 1:
        msg = f'subhourly datasets at more than one interval: {sorted(intervals)}'
        raise ValueError(msg)
    interval = intervals.pop() if intervals else None
    return interval, {table_name(k, interval): k for k in sub}


def tables(assessment, series, subhourly, interval, start, *, no_slots=(), per_station=True):
    """``(slots, {table_name: {site_id: {'name', 'start'}}})`` from an assessment dict (MDC's ``make_stations``,
    which reproduces GDC's tables from GDC's assessment). ``series``: ``{series_key: measurement}``; ``subhourly``:
    ``{table_name: series_key}``; ``no_slots``: series keys that take no slot (event series).

    - ``SLOTS``: every usable series with readings in the cache, at its slot (``slot_s``, set for a sum) or else its
      current logging interval, in seconds;
    - each table: the usable sites active in the last ``ACTIVE_DAYS`` before the assessment that fit ``interval``
      (a ``start`` for it). Each starts at the later of ``start`` (the history start) and its own proposed start, so a
      site cached further back than the rest never drags another into a period the assessment judged unfit (code
      review mdc-gaps-code-1, finding 5). ``per_station=False`` gives every site ``start``, as MDC's
      ``make_stations`` did (kept to rebuild GDC's committed tables byte for byte)."""
    as_of = np.datetime64(assessment['as_of'][:19])
    cutoff = as_of - np.timedelta64(ACTIVE_DAYS, 'D')
    slots = {k: {} for k in series if k not in no_slots}
    subs = {t: {} for t in subhourly}
    for sid, site in sorted(assessment['sites'].items(), key=lambda kv: (len(kv[0]), kv[0])):
        if not site['usable']:
            continue
        for key, meas in series.items():
            rec = site['measurements'].get(meas)
            if rec is None:
                continue
            if key in slots:
                slots[key][sid] = int(rec['slot_s'] or rec['current_interval_s'])
            for t, k in subhourly.items():
                fit = rec['candidates'].get(interval, {}).get('start')
                if k == key and fit is not None and np.datetime64(rec['last'][:19]) >= cutoff:
                    own = f'{fit[:10]}T00:00'
                    begin = own if start is None else (max(start, own) if per_station else start)
                    subs[t][sid] = {'name': site['name'], 'start': begin}
    return slots, subs


def verify(assessment, series, subhourly, groups, interval, subs) -> list:
    """Cross-check each table against the assessment's own verdict for ``interval`` (its ``summary``): a table holds
    no site the summary leaves out for that measurement (does not fit, no cached record, inactive), and every site
    the summary keeps is in the table of each of its measurements. ``groups``: ``{series_key: summary_group}``.
    Returns the problems found."""
    problems = []
    for t, key in subhourly.items():
        meas, grp = series[key], assessment['summary'][groups[key]][interval]
        left = {x['site_id']: x['reasons'] for x in grp['left_out']}
        for sid in subs[t]:
            bad = [r for r in left.get(sid, []) if meas in r.split(':', 1)[-1] or r.startswith('inactive')]
            if bad:
                problems.append(f'{t}: {sid} is left out by the assessment: {bad}')
        for sid in grp['kept']:
            if meas in assessment['sites'][sid]['measurements'] and sid not in subs[t]:
                problems.append(f'{t}: {sid} is kept by the assessment but missing')
    return problems


def render(slots, subs, header, *, history_start=None) -> str:
    """``stations.py``'s text (byte for byte GDC's, given GDC's header and no ``history_start``)."""
    lines = [f'"""{header}"""', '']
    if history_start is not None:
        lines += [f"HISTORY_START = '{history_start}'  # the first whole UTC day of the raw cache", '']
    lines.append('SLOTS = {')
    for key, d in slots.items():
        lines.append(f"    '{key}': {{")
        lines += [f"        '{sid}': {s}," for sid, s in d.items()]
        lines.append('    },')
    lines.append('}')
    for t, d in subs.items():
        lines += ['', f'{t} = {{']
        lines += [f"    '{sid}': {{'name': {json.dumps(v['name'])}, 'start': '{v['start']}'}}," for sid, v in d.items()]
        lines.append('}')
    return '\n'.join(lines) + '\n'


def history_start(cache_dir, server, measurements) -> str | None:
    """The first whole UTC day at or after the earliest cached stamp of the given measurements (``'YYYY-MM-DDT00:00'``),
    or None with an empty cache: the start of every subhourly station and of the history backfill (the raw datasets'
    only history is the cache; Mike, 2026-12-05)."""
    first = None
    for m in measurements:
        d = pathlib.Path(cache_dir).expanduser() / hilltop._slug(server) / hilltop._slug(m.lower())
        for man in d.glob('*/manifest.json'):
            pieces = json.loads(man.read_text(encoding='utf-8')).get('pieces') or []
            for p in pieces:
                with np.load(man.parent / p['file']) as z:
                    if z['t'].size:
                        t0 = int(z['t'][0])
                        first = t0 if first is None else min(first, t0)
                        break
    if first is None:
        return None
    day = 86_400_000_000
    return str(np.datetime64(-(-first // day) * day, 'us').astype('datetime64[m]'))


def stations_text(config, assessment) -> str:
    """``stations.py`` for the council from its assessment: refuses when ``verify`` finds a problem."""
    series = {k: s['measurement'] for k, s in config.SERIES.items()}
    interval, subhourly = subhourly_plan(config)
    groups = {k: g for g, (ms, _st) in assessment_groups(config).items() for k in config.SERIES
              if config.SERIES[k]['measurement'] in ms}  # fmt: skip
    start = history_start(config.CACHE_DIR, hilltop.server_key(config.BASE_URL, config.HTS), series.values())
    # read directly, not through runner._event_gap: that refuses the old SLOTS this command exists to replace
    events = tuple(k for k, s in config.SERIES.items() if s.get('logging') == 'events')
    slots, subs = tables(assessment, series, subhourly, interval, start, no_slots=events)
    if start is None and (any(slots.values()) or any(subs.values())):
        msg = (f'no raw cache under {config.CACHE_DIR!r} for this server: the history start cannot be derived. Run '
               '`stations` on the host that holds the cache (stations.py is left as it is)')  # fmt: skip
        raise ValueError(msg)
    problems = verify(assessment, series, subhourly, groups, interval, subs) if subhourly else []
    if problems:
        raise ValueError('\n'.join(problems))
    n = sum(len(d) for d in slots.values())
    header = (
        f"Each series' logging interval (slot), the subhourly station tables and the history start.\n\n"
        f'Generated on {datetime.datetime.now(datetime.timezone.utc).date()} by `python -m '
        'envlib_ingest_base.hilltop_council stations` from '
        f'assessment/assessment.json (the raw cache). SLOTS holds\nevery usable slot-logged series in the cache ({n}), '
        f'in seconds (an event series, `logging: events`, takes none). A station is in a\nsubhourly table when it was '
        f'active in the last {ACTIVE_DAYS} days and fits the interval. Every station starts at HISTORY_START,\nthe '
        'first whole UTC day of the raw cache, which is all the history these real-time datasets take.\n'
    )
    return render(slots, subs, header, history_start=start)


# --- the command line --------------------------------------------------------------------------------------------


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="A Hilltop council's cache, assessment and station tables.")
    p.add_argument('command', choices=('cache', 'assess', 'stations'))
    p.add_argument('--config', default='config.py', help="the council's config.py (default: ./config.py)")
    span = p.add_mutually_exclusive_group()
    span.add_argument('--days', type=float, help='cache: the last N days of each series')
    span.add_argument('--whole', action='store_true', help="cache: each series' whole reachable record")
    p.add_argument('--sites', help='cache: comma-separated SiteIDs (default: every usable site)')
    p.add_argument('--estimate', action='store_true', help='cache: report the cost; cache nothing')
    p.add_argument('--pause', type=float, default=1.0, help='cache: seconds between sites (default 1)')
    p.add_argument('--important', help='assess: a text file of SiteIDs or SiteNames, one per line')
    p.add_argument('--as-of', help='assess: the assessment time (default now)')
    p.add_argument('--out', help='assess: the output directory (default assessment/ beside config); stations: the '
                                 'file (default stations.py beside config)')  # fmt: skip
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', datefmt='%H:%M:%S')
    config = load_config(args.config)
    here = pathlib.Path(args.config).resolve().parent
    if args.command == 'cache':
        if args.days is None and not args.whole:
            p.error('cache needs --days N or --whole')
        traffic = Traffic()
        adapter = make_adapter(config, hooks={'response': traffic.hook})
        wanted = None if not args.sites else {x.strip() for x in args.sites.split(',') if x.strip()}
        now = np.datetime64(datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None), 'us')
        days = None if args.whole else args.days
        if args.estimate:
            cache_estimate(config, adapter, traffic, wanted, days, now)
            return 0
        return 1 if cache_pull(config, adapter, traffic, wanted, days, now, args.pause)['failed'] else 0
    if args.command == 'assess':
        important = []
        if args.important:
            important = [x.strip() for x in pathlib.Path(args.important).read_text(encoding='utf-8').splitlines()
                         if x.strip()]  # fmt: skip
        a = assess(config, important=important, as_of=args.as_of)
        for path in hilltop_assess.write(a, args.out or here / 'assessment').values():
            print(path)  # noqa: T201 - the command's output
        return 0
    a = json.loads((here / 'assessment' / 'assessment.json').read_text(encoding='utf-8'))
    out = pathlib.Path(args.out) if args.out else here / 'stations.py'
    out.write_text(stations_text(config, a), encoding='utf-8')
    print(out)  # noqa: T201 - the command's output
    return 0


if __name__ == '__main__':
    sys.exit(main())
