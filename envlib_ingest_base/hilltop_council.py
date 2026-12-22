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
    ``HISTORY_START`` (the first whole UTC day of the raw cache);
  - ``overlap (--restricted-toml FILE | --public-only) [--near-km KM] [--out FILE]`` (0.13.0): each rain gauge the
    council's server lists, against every other owner's sensor-recorded hourly rain station in envlib, so no station
    is published twice (``overlap``).

  When the config's directory has no ``stations.py`` yet, an empty one is written first, so a new council's
  ``config.py`` (which imports it) loads.

The config module provides ``BASE_URL``, ``HTS``, ``UTC_OFFSET``, ``SERIES``, ``usable`` (for example
``hilltop.site_rule(...)``), ``CACHE_DIR`` and ``DATASETS``; a council whose series name several measurements
(0.13.0) also sets ``MEASUREMENTS = stations.MEASUREMENTS``, the recorded choice the adapter follows.

A council on a 52North SOS server (0.15.0; BOPRC, ORC) sets ``SOURCE = 'sos'``, ``BASE_URL`` (the service endpoint;
no ``HTS``) and ``UTC_OFFSET = '+00:00'``; its measurement names are ``<Parameter>.<Label>`` (module ``sos``). Every
command here works on it unchanged.
"""

from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import logging
import math
import os
import pathlib
import sys
import time
import urllib.parse
import urllib.request

import numpy as np
import pandas as pd
from envlib.vocabularies import frequency_entry

from envlib_ingest_base import hilltop, hilltop_assess
from envlib_ingest_base.runner import SeriesRefused

try:  # the [sos] extra (ThinSOS >= 0.2.0), needed only by a council with SOURCE = 'sos'
    from envlib_ingest_base import sos
except ImportError as _e:  # no ThinSOS, or an older one without SOSError (review sos-adapter-code-1, finding A)
    sos, _SOS_MISSING = None, _e
else:
    _SOS_MISSING = None

try:  # the standard library from Python 3.11; the package supports 3.10
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    import tomli as tomllib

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
             encodings=None, subhourly_max_gap=None, variables=VARIABLES, quality_codes=True) -> dict:  # fmt: skip
    """A Hilltop council's ``DATASETS``: hourly flow and stage (time-weighted means) and rain (totals) at every usable
    site, plus a dataset at ``interval`` for each variable in ``subhourly``, holding the stations of its table in
    ``stations`` (``table_name``; a table not there yet is empty). Metadata as GDC's: ``owner``, CC-BY-4.0,
    ``preliminary``, the revision policy in every description. ``encodings`` overrides ``ENCODINGS`` per variable.
    ``subhourly_max_gap`` (0.13.0): the subhourly rain dataset's own event-sum ``max_gap``, for a council whose rain
    logs events (``runner._event_gap`` refuses an event series at a subhourly interval without one); no key is added
    when it is None, so the slot-logging councils' definitions are unchanged.

    0.15.0, for SOS councils: ``variables`` limits the datasets to those variables (ORC serves no stage), and
    ``quality_codes=False`` builds datasets without a quality-code variable, for a source that serves none; their
    descriptions leave out the NEMS sentence. The defaults leave every Hilltop council's definitions unchanged.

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
    unknown_vars = sorted(set(variables) - set(VARIABLES))
    if unknown_vars or not variables:
        msg = f'variables {sorted(variables)} must be a non-empty subset of {VARIABLES}'
        raise ValueError(msg)
    revisions = (
        f'Values are as served by {abbrev} within 7 days of each reading; later revisions by the council are '
        f'not followed, and a reading {abbrev} deletes is not removed.'
    )
    if quality_codes:
        revisions += (f' Each value carries the worst NEMS quality code of the readings it was computed from (0 means '
                      f'not yet processed by {abbrev}).')  # fmt: skip
    text = {
        'streamflow': f'River discharge at {council} ({abbrev}) gauging sites, {region}, New Zealand (rated flow).',
        'gage_height': (
            f'River and stream water level (stage) at {abbrev} sites, {region}, New Zealand, relative to each site '
            'datum.'
        ),
        'precipitation': f'Precipitation at {abbrev} rain gauges, {region}, New Zealand (tipping-bucket totals).',
    }
    unknown = sorted(set(subhourly) - set(variables))
    if unknown or (subhourly and interval is None):
        msg = f'subhourly {sorted(subhourly)} needs an interval and variables from {tuple(variables)}'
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
                'quality_code': bool(quality_codes)}  # fmt: skip

    if stations is not None and subhourly:
        want = {table_name(SERIES_OF[v], interval) for v in subhourly}
        have = {a for a in dir(stations) if a.isupper() and isinstance(getattr(stations, a), dict)} - {
            'SLOTS', 'MEASUREMENTS'}  # fmt: skip
        if want - have and have - want:  # tables under other names: an older stations.py (MDC's *_SUBHOURLY)
            msg = (f'stations.py holds tables {sorted(have - want)} but not {sorted(want - have)}: regenerate it '
                   '(delete stations.py, then `python -m envlib_ingest_base.hilltop_council stations`)')  # fmt: skip
            raise ValueError(msg)
    out = {}
    for v in VARIABLES:
        if v not in variables:
            continue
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
        if v == 'precipitation' and subhourly_max_gap is not None:
            out[f'{_KIND[v][4]}_{interval}']['max_gap'] = subhourly_max_gap
    return out


# --- the config ---------------------------------------------------------------------------------------------

BOOTSTRAP = '''"""Station tables: none yet. Written empty by `python -m envlib_ingest_base.hilltop_council` so that
config.py loads before the first assessment; replace it with `... hilltop_council stations --config config.py`."""

SLOTS = {}
HISTORY_START = None
MEASUREMENTS = {}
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


SOURCES = ('hilltop', 'sos')


def source_kind(config) -> str:
    """``config.SOURCE`` (0.15.0): ``'hilltop'`` (the default) or ``'sos'`` (a 52North SOS server, ``sos``; needs the
    ``[sos]`` extra)."""
    kind = getattr(config, 'SOURCE', 'hilltop')
    if kind not in SOURCES:
        msg = f'config.SOURCE {kind!r} is not one of {SOURCES}'
        raise ValueError(msg)
    if kind == 'sos' and sos is None:
        msg = f"config.SOURCE is 'sos', but the [sos] extra (ThinSOS >= 0.2.0) is not importable: {_SOS_MISSING}"
        raise ModuleNotFoundError(msg) from _SOS_MISSING
    return kind


def server_key(config) -> str:
    """The council's cache key: ``hilltop.server_key(BASE_URL, HTS)``, or ``sos.server_key(BASE_URL)``."""
    if source_kind(config) == 'sos':
        return sos.server_key(config.BASE_URL)
    return hilltop.server_key(config.BASE_URL, config.HTS)


def source(config, **requests_kwargs):
    """The council's source: a ``hilltop.HilltopSource``, or a ``sos.SosSource`` for ``SOURCE = 'sos'`` (which takes
    only ``hooks`` of the requests keywords)."""
    if source_kind(config) == 'sos':
        if os.environ.get(hilltop.VIA_ENV) is not None:  # a route for Hilltop only: say so rather than ignore it
            logger.warning('%s is set but applies to Hilltop sources only: this SOS source goes direct',
                           hilltop.VIA_ENV)  # fmt: skip
        return sos.SosSource(config.BASE_URL, hooks=requests_kwargs.get('hooks'))
    return hilltop.HilltopSource(config.BASE_URL, config.HTS, utc_offset=config.UTC_OFFSET, **requests_kwargs)


def make_adapter(config, **requests_kwargs) -> hilltop.HilltopAdapter:
    """The council's adapter (what its ``ingest.py`` passes to ``runner.main``): ``HilltopAdapter``, or
    ``sos.SosAdapter`` for ``SOURCE = 'sos'``."""
    cls = sos.SosAdapter if source_kind(config) == 'sos' else hilltop.HilltopAdapter
    return cls(source(config, **requests_kwargs), config.SERIES, usable=config.usable, cache_dir=config.CACHE_DIR,
               measurements=getattr(config, 'MEASUREMENTS', None), clocks=getattr(config, 'SITE_CLOCKS', None),
               early_heartbeats=getattr(config, 'EARLY_HEARTBEATS', ()))  # fmt: skip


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
        rows, listing = adapter.discover(key)
        empty = getattr(adapter, '_empty_lists', {}).get(key)
        if empty:  # the resolution would read the missing name's sites as served by their other names
            names = ' and '.join(repr(n) for n in empty)
            msg = f'series {key!r}: the {names} SiteList has no sites (a failed request, or a name it does not know)'
            raise hilltop.FetchError(msg)
        units = dict(hilltop.series_names(s, key))
        if save:
            for name, listed in adapter._listed[key].items():
                hilltop.save_sites(listed, config.CACHE_DIR, src.server, name)
        logger.info('%s (%s): %d usable sites', key, ', '.join(units), len(rows))
        for sid in sorted(rows, key=lambda x: (len(x), x)):
            if wanted and sid not in wanted:
                continue
            row = rows[sid]
            try:
                ml = src.measurement_list(row['SiteName'])
            except Exception as e:  # one failed request skips that site, unless the server is down
                streak += 1
                if streak >= src.max_consecutive_failures:
                    raise
                logger.warning('%s %s: the MeasurementList request failed; skipped: %s', key, sid, e)
                failed.append(f'{key} {sid}')
                continue
            streak = 0
            # every name listing the site (0.13.0): the assessment chooses among them by their cached records
            for name in listing[sid]:
                try:
                    m = src.measurement(row['SiteName'], name, variable=s['variable'], statistic=s['statistic'], ml=ml)
                except hilltop.SiteRefused as e:
                    logger.warning('%s %s: refused: %s', key, sid, e)
                    continue
                if getattr(src, 'UNITS_PER_RESPONSE', False):
                    # an SOS listing carries no unit (0.15.0): the cache checks every answer against config's, so a
                    # backfill from it never stores what an update refuses (review sos-adapter-plan-1, finding B)
                    m = dict(m, units=units[name], variable=s['variable'],
                             factor=hilltop.UNITS[s['variable']][units[name]])  # fmt: skip
                elif not hilltop.unit_matches(m, s['variable'], units[name]):
                    logger.warning('%s %s: units %r, config expects %r; refused', key, sid, m.get('Units'), units[name])
                    continue
                yield key, s, sid, row, m
    if failed:
        logger.warning('skipped after a failed MeasurementList request: %s (run the pull again for them, with --sites)',
                       ', '.join(failed))  # fmt: skip


def _window(m, offset, now, days):
    # a site whose logger runs ahead of the server's offset stamps past now (0.14.0); a piece's key is its request.
    # A To of None (an SOS listing's end, a snapshot; 0.15.0) is never used. A Hilltop To is a Timestamp or NaT.
    end = now + hilltop.REQUEST_AHEAD if m['To'] is None else min(_utc(m['To'], offset), now + hilltop.REQUEST_AHEAD)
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
            except SeriesRefused as e:  # answered in another unit (0.15.0): skipped, never a streak
                streak = 0
                logger.warning('%s %s: refused: %s', key, sid, e)
                continue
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
        pieces = getattr(src, 'requests_for', _pieces)  # an SOS source: one request per 31 days (0.15.0)
        req = pieces(rate, span_days) if span_days > 0 else 0
        total_n += n
        total_req += req
        rows.append((key, sid, row['SiteName'], round(span_days, 1), int(rate), int(n), req))
        logger.info('%s %s %s: %.1f days, %d readings/day now -> ~%d readings, %d requests', key, sid,
                    row['SiteName'], span_days, rate, n, req)  # fmt: skip
    lo, hi = (total_n * b / 1e9 for b in BYTES_PER_READING)
    kind = 'an UPPER BOUND (every day at the current logging rate)' if days is None else 'an estimate'
    if getattr(src, 'KIND', 'hilltop') == 'sos':  # no MeasurementList or SiteList; GetData's byte rate does not apply
        print(f'\n{len(rows)} series; ~{total_n / 1e6:.1f} M readings; ~{total_req} GetObservation requests (+ 1 '  # noqa: T201
              f'GetDataAvailability, + 1 GetFeatureOfInterest). This is {kind}.')  # fmt: skip
    else:
        # one MeasurementList per series and site, one SiteList per measurement name (0.13.0: several per series)
        n_ml = len({(r[0], r[1]) for r in rows})
        n_sl = sum(len(names_of(config, k)) for k in config.SERIES)
        print(f'\n{len(rows)} series; ~{total_n / 1e6:.1f} M readings; {lo:.2f}-{hi:.2f} GB; ~{total_req} GetData '  # noqa: T201
              f'requests (+ {n_ml} MeasurementList, + {n_sl} SiteList). This is {kind}.')  # fmt: skip
    print(f'The estimate itself took {traffic.requests} requests and {traffic.bytes / 1e6:.1f} MB.')  # noqa: T201
    return rows


def cache_pull(config, adapter, traffic, wanted, days, now, pause) -> dict:
    """Cache every job's window. Each site's pieces record the moment they were requested (the pull's ``now`` advanced
    by the time elapsed since it began): a reading newer than the pull's start is no sign of a logger running ahead
    (review sos-adapter-code-1, finding C: one ``fetched_at`` for a long pull made ``record`` refuse the sites fetched
    late). A unit refusal (``SeriesRefused``) is reported but does not count toward ``CACHE_STOP_AFTER_FAILURES``: the
    server answered (finding E)."""
    src = adapter.source
    run = {'started': str(now), 'days': days, 'sites': [], 'failed': []}
    failures = 0
    began = time.monotonic()
    for key, _s, sid, row, m in cache_jobs(config, adapter, wanted, save=True):
        start, end = _window(m, src._offset, now, days)
        if start >= end:
            logger.info('%s %s: nothing to fetch (%s .. %s)', key, sid, start, end)
            continue
        r0, b0, t0 = traffic.requests, traffic.bytes, time.monotonic()
        fetched = np.datetime64(now, 'us') + np.timedelta64(int((t0 - began) * 1e6), 'us')
        try:
            man = hilltop.cache_record(src, sid, row, m, config.CACHE_DIR, start=start, end=end, now=fetched)
        except SeriesRefused as e:  # the server answered, in another unit: reported, never a streak
            failures = 0
            run['failed'].append({'series': key, 'site_id': sid, 'error': str(e)})
            logger.error('%s %s %s: REFUSED: %s', key, sid, row['SiteName'], e)
            continue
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
    return {'_'.join(keys): (tuple(n for k in keys for n in names_of(config, k)), s) for s, keys in groups.items()}


def names_of(config, key) -> list:
    """Series ``key``'s measurement names in order of preference (``hilltop.series_names``, without units)."""
    return [n for n, _u in hilltop.series_names(config.SERIES[key], key)]


def _events(config) -> dict:
    """``{measurement: {'freq', 'max_gap', 'live_gap'}}`` for each name of an event series that feeds a subhourly
    dataset with its own ``max_gap`` (the assessment judges that interval by the event fit)."""
    out = {}
    for cfg in config.DATASETS.values():
        s = config.SERIES[cfg['series']]
        if s.get('logging') == 'events' and cfg.get('max_gap') is not None:
            for n in names_of(config, cfg['series']):
                out[n] = {'freq': cfg['metadata']['frequency_interval'], 'max_gap': cfg['max_gap'],
                          'live_gap': s['max_gap']}  # fmt: skip
    return out


def resolution(config, server) -> dict:
    """``{series_key: {SiteID: {'name', 'listed'}}}`` for every series that names several measurements: every site of
    the saved SiteLists, each resolved by ``hilltop.resolve`` with its pin and the activity of its cached records. A
    name is active at a site when its last cached reading is within ``ACTIVE_DAYS`` of the site's freshest name: judged
    among the site's own records, never against the clock, so an assessment long after the pull, or after `cache
    --sites` refreshed only other sites, resolves as one right after it (review wcrc-names-code-1, finding 6). What the
    assessment judges each site on, and (for the usable, not excluded sites) what ``stations.py`` records
    (``MEASUREMENTS``). A pin to a name that does not list its site raises."""
    out = {}
    window = np.timedelta64(ACTIVE_DAYS, 'D')
    for key, s in config.SERIES.items():
        names = names_of(config, key)
        if len(names) == 1:
            continue
        rows = {n: hilltop_assess._latest_sites(config.CACHE_DIR, server, n) for n in names}
        listed = {n: set(r) for n, r in rows.items()}
        last = {}  # SiteID -> {name: its last cached reading}
        for n in names:
            for sid in listed[n]:
                t, _v, _q = hilltop.read_record(config.CACHE_DIR, server, n, sid)
                if t.size:
                    last.setdefault(sid, {})[n] = t[-1]
        active = {}
        for sid, by_name in last.items():
            newest = max(by_name.values())
            for n, t_last in by_name.items():
                if t_last >= newest - window:
                    active.setdefault(n, set()).add(sid)
        resolved, problems = hilltop.resolve(names, hilltop.site_measurements(s, key), listed, active)
        if problems:
            raise ValueError('; '.join(f'series {key!r}: {p}' for p in problems))
        out[key] = resolved
    return out


def assess(config, *, important=(), as_of=None, candidates=hilltop_assess.CANDIDATES) -> dict:
    """``hilltop_assess.assess`` on the council's raw cache, with config's groups, site rule, unit factors and each
    series' exclusions. A series that names several measurements is resolved first (``resolution``): each site is
    judged on its chosen name only, and the choice is kept in the assessment's ``resolved`` for ``stations``."""
    server = server_key(config)
    as_of = np.datetime64('now', 'us') if as_of is None else np.datetime64(as_of, 'us')
    factors, excluded = {}, {}
    for k, s in config.SERIES.items():
        for n in names_of(config, k):
            if s.get('site_factors'):
                factors[n] = hilltop.site_factors(s, k)
            if s.get('excluded'):
                excluded[n] = hilltop.site_excluded(s, k)
    resolved = resolution(config, server)
    chosen = {}
    for key, sites in resolved.items():
        for n in names_of(config, key):
            chosen[n] = {sid for sid, r in sites.items() if r['name'] == n}
    a = hilltop_assess.assess(config.CACHE_DIR, server, assessment_groups(config), important=important, as_of=as_of,
                              candidates=candidates, usable=config.usable, factors=factors, excluded=excluded,
                              events=_events(config), chosen=chosen, utc_offset=config.UTC_OFFSET,
                              clocks=hilltop.site_clocks(getattr(config, 'SITE_CLOCKS', None),
                                                         config.UTC_OFFSET))  # fmt: skip
    if resolved:
        a['resolved'] = resolved
    return a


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
            # a series naming several measurements is measured under each site's chosen name only (assess's chosen)
            rec = next((site['measurements'][m] for m in _as_list(meas) if m in site['measurements']), None)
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
        ms, grp = set(_as_list(series[key])), assessment['summary'][groups[key]][interval]
        left = {x['site_id']: x['reasons'] for x in grp['left_out']}
        for sid in subs[t]:
            # names matched whole (0.13.0): 'Stage' is a substring of 'Stage (radar)' (review wcrc-names-plan-1)
            bad = [r for r in left.get(sid, []) if ms & set(_reason_names(r)) or r.startswith('inactive')]
            if bad:
                problems.append(f'{t}: {sid} is left out by the assessment: {bad}')
        for sid in grp['kept']:
            if ms & set(assessment['sites'][sid]['measurements']) and sid not in subs[t]:
                problems.append(f'{t}: {sid} is kept by the assessment but missing')
    return problems


def _as_list(meas) -> list:
    """A series' measurement (``tables``/``verify`` take a name or a list of names, in order of preference)."""
    return [meas] if isinstance(meas, str) else list(meas)


def _reason_names(reason) -> list:
    """The measurement names a reason names ('does not fit: Stage (radar), Flow (radar)'), or none."""
    return [x.strip() for x in reason.split(':', 1)[1].split(',')] if ':' in reason else []


def render(slots, subs, header, *, history_start=None, measurements=None) -> str:
    """``stations.py``'s text (byte for byte GDC's, given GDC's header and no ``history_start``). ``measurements``
    (0.13.0): the recorded choice, ``{series_key: {SiteID: {'name', 'listed'}}}``, written as ``MEASUREMENTS``."""
    lines = [f'"""{header}"""', '']
    if history_start is not None:
        lines += [f"HISTORY_START = '{history_start}'  # the first whole UTC day of the raw cache", '']
    if measurements:
        lines.append('MEASUREMENTS = {')
        for key, d in measurements.items():
            lines.append(f"    '{key}': {{")
            lines += [f"        '{sid}': {{'name': {json.dumps(r['name'], ensure_ascii=False)}, "
                      f"'listed': {json.dumps(list(r['listed']), ensure_ascii=False)}}},"
                      for sid, r in d.items()]  # fmt: skip
            lines.append('    },')
        lines += ['}', '']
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
    series = {k: names_of(config, k) for k in config.SERIES}
    interval, subhourly = subhourly_plan(config)
    groups = {k: g for g, (ms, _st) in assessment_groups(config).items() for k in config.SERIES
              if set(series[k]) <= set(ms)}  # fmt: skip
    start = history_start(config.CACHE_DIR, server_key(config),
                          [n for ns in series.values() for n in ns])  # fmt: skip
    # the recorded choice: the usable, not excluded sites of each series that names several measurements
    measurements = {}
    for key, sites in (assessment.get('resolved') or {}).items():
        excluded = hilltop.site_excluded(config.SERIES[key], key)
        measurements[key] = {sid: r for sid, r in sorted(sites.items(), key=lambda kv: (len(kv[0]), kv[0]))
                             if sid not in excluded and assessment['sites'].get(sid, {}).get('usable')}  # fmt: skip
    missing = sorted(k for k in config.SERIES if len(series[k]) > 1 and k not in measurements)
    if missing:
        msg = (f'series {missing} name several measurements but the assessment holds no resolution for them: run '
               '`assess` with this toolkit first')  # fmt: skip
        raise ValueError(msg)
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
    if measurements:
        header += ('\nMEASUREMENTS records, for each series that names several measurements, the name each site is '
                   'fetched under\n(its pin, else the first name active in the cache, else the first listing it) and '
                   'the names that listed it;\nthe runs follow it and alarm when the listing changes.\n')  # fmt: skip
    return render(slots, subs, header, history_start=start, measurements=measurements)


# --- overlap: the council's rain gauges against envlib's ---------------------------------------------------------

PUBLIC_API = 'https://api.envlib.xyz'
OVERLAP_NEAR_KM = 2.0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """No request follows a redirect: urllib would send the restricted API's access headers to the new host
    (review wcrc-names-plan-1, finding 10). A redirect is an ``HTTPError``."""

    def redirect_request(self, *_a, **_k):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _api_get(url, headers):
    if urllib.parse.urlsplit(url).scheme not in ('https', 'http'):  # no file: or custom scheme from a toml
        msg = f'not an http(s) URL: {url!r}'
        raise ValueError(msg)
    req = urllib.request.Request(url, headers={'User-Agent': 'envlib-ingest-base'} | headers)  # noqa: S310 - checked
    with _OPENER.open(req, timeout=120) as r:
        return json.load(r)


def envlib_rain_stations(base, headers, *, owners_excluded, label, get=_api_get) -> list:
    """Every station of every sensor-recorded hourly precipitation dataset in one EDR API's catalogue, but those of
    ``owners_excluded`` (the council's own): ``[{'catalogue', 'owner', 'dataset_id', 'name', 'ref', 'lon', 'lat'}]``.
    The catalogue's pages are followed on ``base`` only; a simulation (the WRF hindcast) is not a gauge."""
    out, url = [], f'{base}/catalogue?variable=precipitation&frequency_interval=1h&limit=100'
    while url:
        if not url.startswith(base + '/'):
            msg = f'the {label} catalogue pointed its next page at another host: {url}'
            raise ValueError(msg)
        page = get(url, headers)
        for e in page['entries']:
            m = e['metadata']
            if m.get('method') != 'sensor_recording' or m.get('owner') in owners_excluded:
                continue
            locs = get(f'{base}/collections/{e["dataset_id"]}/locations?f=json', headers)
            for f in locs['features']:
                pr = f.get('properties', {})
                lon, lat = f['geometry']['coordinates'][:2]
                out.append({'catalogue': label, 'owner': m['owner'], 'dataset_id': e['dataset_id'],
                            'name': pr.get('label'), 'ref': pr.get('station_ref'), 'lon': lon, 'lat': lat})  # fmt: skip
        url = next((ln['href'] for ln in page.get('links', []) if ln.get('rel') == 'next'), None)
    return out


def _km(lon1, lat1, lon2, lat2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def nearest(gauges, stations) -> list:
    """Each gauge (``{'site_id', 'name', 'lon', 'lat', ...}``) with its nearest station (``envlib_rain_stations``) and
    the distance in km, nearest first; a tie goes to the first station given. Gauges without coordinates come last,
    with ``nearest`` and ``km`` None."""
    rows = []
    for g in gauges:
        if g.get('lon') is None or g.get('lat') is None or not stations:
            rows.append(dict(g, nearest=None, km=None))
            continue
        dist = [_km(g['lon'], g['lat'], s['lon'], s['lat']) for s in stations]
        i = int(np.argmin(dist))
        rows.append(dict(g, nearest=stations[i], km=round(dist[i], 2)))
    return sorted(rows, key=lambda r: (r['km'] is None, r['km'] if r['km'] is not None else 0.0))


def overlap(config, *, restricted_toml=None, near_km=OVERLAP_NEAR_KM) -> dict:
    """The council's rain gauges against envlib's (the item "Survey each remaining Hilltop council before its plan"):
    every gauge its rain series' SiteLists list, usable or not and with or without coordinates, with config's verdict,
    beside the nearest sensor-recorded hourly rain station of another owner in envlib. A council server carries other
    networks' gauges (FENZ's, ESNZ's, MetService's, a neighbour council's), often without an authority, and a station
    can sit kilometres from its copy, so read the names as well as the distances. ESNZ's and MetService's stations are
    in the restricted catalogue, reached with ``restricted_toml`` (``[access]``: ``url``, ``client_id``,
    ``client_secret``; never printed). Returns ``{'catalogues', 'near_km', 'rows'}``."""
    access = None
    if restricted_toml is not None:  # read and checked before any request
        access = tomllib.loads(pathlib.Path(restricted_toml).expanduser().read_text(encoding='utf-8'))['access']
        if urllib.parse.urlsplit(access['url']).scheme != 'https':
            msg = 'the restricted toml must name an https URL: its access headers never travel in clear'
            raise ValueError(msg)
    owners = {cfg['metadata']['owner'] for cfg in config.DATASETS.values()}
    stations = envlib_rain_stations(PUBLIC_API, {}, owners_excluded=owners, label='commons')
    catalogues = ['commons']
    if access is not None:
        headers = {'CF-Access-Client-Id': access['client_id'], 'CF-Access-Client-Secret': access['client_secret']}
        stations += envlib_rain_stations(access['url'].rstrip('/'), headers, owners_excluded=owners,
                                         label='restricted')  # fmt: skip
        catalogues.append('restricted')
    src = source(config)
    gauges, seen = [], set()
    for key, s in config.SERIES.items():
        if s['variable'] != 'precipitation':
            continue
        excluded = hilltop.site_excluded(s, key)
        for name in names_of(config, key):
            rows, no_coords, problems = src.site_rows(name)
            for sid, row in rows.items():
                if sid in seen:
                    continue
                seen.add(sid)
                usable = bool(config.usable(sid, row)) and sid not in excluded
                gauges.append({'site_id': sid, 'name': row['SiteName'], 'lon': row['lon'], 'lat': row['lat'],
                               'authority': row.get('RecordingAuthority1'), 'usable': usable})  # fmt: skip
            # a gauge with a missing or shared SiteID is never published, but it may still be a copy of a station:
            # named, never dropped (review wcrc-names-code-1, finding 7)
            gauges += [{'site_id': p['site_id'], 'name': r['SiteName'], 'lon': r['lon'], 'lat': r['lat'],
                        'authority': r.get('RecordingAuthority1'), 'usable': False, 'problem': p['message']}
                       for p in problems for r in p['rows']]  # fmt: skip
            gauges += [{'site_id': None, 'name': n, 'lon': None, 'lat': None, 'authority': None, 'usable': False}
                       for n in no_coords if n not in {g['name'] for g in gauges}]  # fmt: skip
    return {'catalogues': catalogues, 'near_km': near_km, 'rows': nearest(gauges, stations)}


def overlap_text(result) -> str:
    """The overlap's report: the gauges within ``near_km`` of an envlib station (a usable one is a possible
    duplicate), the gauges left out and further away (compare the names), and the gauges without coordinates."""

    def show(r):
        n = r['nearest']
        verdict = 'usable' if r['usable'] else ('SiteID problem' if r.get('problem') else 'left out')
        return (f'  {r["km"]:6.2f} km  {r["name"]} ({r["site_id"]}, {r["authority"] or "no authority"}; {verdict})  ~  '
                f'{n["owner"]}: {n["name"]} ({n["ref"]})')  # fmt: skip

    rows, near = result['rows'], result['near_km']
    lines = [f'Catalogues consulted: {", ".join(result["catalogues"])}.'
             + ('' if 'restricted' in result['catalogues'] else ' ESNZ and MetService were NOT compared.'),
             f'{len(rows)} rain gauges. Within {near} km of an envlib station (a usable one is a possible duplicate):']
    lines += [show(r) for r in rows if r['km'] is not None and r['km'] <= near]
    lines.append(f'Left out and further than {near} km (compare the names: a station can sit km from its copy):')
    lines += [show(r) for r in rows if r['km'] is not None and r['km'] > near and not r['usable']]
    far = sum(1 for r in rows if r['km'] is not None and r['km'] > near and r['usable'])
    lines.append(f'Usable and further than {near} km: {far}.')
    none = [r['name'] for r in rows if r['km'] is None]
    if none:
        lines.append(f'No coordinates (not compared): {", ".join(none)}.')
    return '\n'.join(lines) + '\n'


# --- the command line --------------------------------------------------------------------------------------------


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="A Hilltop council's cache, assessment and station tables.")
    p.add_argument('command', choices=('cache', 'assess', 'stations', 'overlap'))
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
                                 'file (default stations.py beside config); overlap: the JSON file (default '
                                 '~/data/hilltop-surveys/<server>/rain-overlap.json, outside the repo: it names '
                                 'restricted stations)')  # fmt: skip
    cat = p.add_mutually_exclusive_group()
    cat.add_argument('--restricted-toml', help="overlap: the restricted API's access toml ([access] url, client_id, "
                                               'client_secret), for ESNZ and MetService')  # fmt: skip
    cat.add_argument('--public-only', action='store_true', help='overlap: compare with the commons only')
    p.add_argument('--near-km', type=float, default=OVERLAP_NEAR_KM, help='overlap: the distance reported as near')
    args = p.parse_args(argv)
    if args.command == 'overlap' and not (args.restricted_toml or args.public_only):
        p.error('overlap needs --restricted-toml FILE (ESNZ and MetService are in the restricted catalogue) or '
                '--public-only')  # fmt: skip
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
    if args.command == 'overlap':
        result = overlap(config, restricted_toml=args.restricted_toml, near_km=args.near_km)
        print(overlap_text(result))  # noqa: T201 - the command's output
        server = hilltop._slug(server_key(config))
        out = pathlib.Path(args.out or f'~/data/hilltop-surveys/{server}/rain-overlap.json').expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding='utf-8')
        print(out)  # noqa: T201 - the command's output
        return 0
    a = json.loads((here / 'assessment' / 'assessment.json').read_text(encoding='utf-8'))
    out = pathlib.Path(args.out) if args.out else here / 'stations.py'
    out.write_text(stations_text(config, a), encoding='utf-8')
    print(out)  # noqa: T201 - the command's output
    return 0


if __name__ == '__main__':
    sys.exit(main())
