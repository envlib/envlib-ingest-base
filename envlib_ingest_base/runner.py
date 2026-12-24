"""A system-agnostic runner for station sources: one council's datasets, kept up to date on the commons.

A council's repo supplies only a config module and an adapter (``hilltop.HilltopAdapter`` for Hilltop
servers; any object with the four ``Adapter`` methods works). The runner owns the loop, the windows, the
guards and the publishing, so a fix lands once for every council. It is ECan's ``raw/ingest.py`` engine,
generalised (ECan itself runs on it since 2026-12-24).

**One fetch per series per run.** Every series a run needs is fetched once, and its raw readings feed every
dataset built from that series (an hourly mean and a subhourly mean of the same flow, say). Every value is
computed here from raw readings; a server's own aggregates are never used (Hilltop's fill unmarked holes).

**Windows.** An update publishes ``[floor_hour(now) - UPDATE_HOURS, now]``; once a day, at
``DEEP_UTC_HOUR``, the run publishes the last ``DEEP_DAYS`` instead and runs the adapter's measurement check.
Each raw request starts ``LEAD_HOURS`` before the published range, and outputs before the range are
discarded, so a window's partial first interval never replaces a complete one. The newest end of a window
has no later readings: at a station that logs irregularly, an update can store an interval that a single
build over the whole period would refuse, and later runs cannot remove it (accepted, plan 2 decision D9;
the station's alarm flags it).

**Commands** (``main``):

- ``update`` (the cron): the windows above. A dataset whose remote is missing raises: the cron never
  creates or backfills.
- ``create [--dataset NAME]``: the first publish, from the last ``DEEP_DAYS``; without ``--dataset``, every
  dataset whose remote is missing, fetching each series once.
- ``backfill --dataset NAME --stations A,B --end END [--start --lease]``: supervised. Merges history from the
  adapter's record store (a council's raw cache) into the live dataset, extending its axis backwards and
  filling only what is missing (``merge_dataset(allow_prepend=True, fill_only=True)``). It also repairs a
  hole older than the deep window, and gives a late-joining station its history. ``--stations all`` (0.12.0)
  takes the dataset's table or every usable site; without ``--start``, ``config.HISTORY_START`` (when set) is
  the start, and the log says so.
- ``check``: a dry run: discovery, the config's station tables against the live site list, the windows, each
  dataset's config id beside the stored one, and (0.12.0) the member key's write probe.

**The config module** provides ``SERIES`` (``{key: {...}}``, read by the adapter; from 0.12.0 a sum series may
declare ``'logging': 'events'`` with ``'max_gap'`` for a tipping bucket that logs each tip, see ``_event_gap``),
``DATASETS`` (``{name:
{'series', 'metadata', 'variable', 'units', 'standard_name', 'encoding', 'member_key', 'stations',
'quality_code'}}``; ``stations`` is ``None`` for every usable site, or a table ``{ref: {'start': ...}}``
for a subhourly dataset), ``SLOTS`` (``{series_key: {ref: seconds}}``, each station's logging interval),
``UPDATE_HOURS``, ``DEEP_DAYS``, ``DEEP_UTC_HOUR``, ``LEAD_HOURS``, ``HORIZON_MARGIN_HOURS``, ``LOCK_LEASE``
and ``MEMBER_TOML``. Optional (0.11.0): ``SOURCE_REACH_HOURS`` (a source that serves only its last N hours;
every window is clamped inside it), ``ACCEPTED_SUFFIXES`` and ``ACCEPTED_REFS`` (the operator guard: every ref
written must carry an accepted suffix or be listed), and ``STOP_AFTER_FAILURES``. Optional (0.11.2): ``CATALOGUE``
(``{'env', 'toml', 'section', 'db_key'}``: a catalogue other than the commons, pinned to its key; see
``load_catalogue``). Scripts beside ``main`` build their publisher with ``publisher(config, local)``, never from a
toml themselves, so the pin holds for them too.

**Optional adapter methods** (0.11.0): ``retired_stations(key)`` (history-only stations for the backfills) and
``record_values(name, ref, start, end)`` (values already at a dataset's interval, for ``backfill --as-given``).
An adapter raises ``SeriesRefused`` to skip one series at one site, and ``SourceAccessDenied`` to stop the run.
No stored interval ends after a station's last reading (0.11.0).
"""

from __future__ import annotations

import argparse
import datetime
import logging
import os
import re
import sys
import tempfile
from typing import Protocol

import cfdb
import ebooklet
import envlib
import numpy as np
import sentry_sdk
from cfdb import open_dataset
from envlib import Catalogue, Metadata
from envlib.vocabularies import frequency_entry
from sentry_sdk.integrations.logging import LoggingIntegration

try:  # the standard library from Python 3.11; the package supports 3.10
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    import tomli as tomllib

from envlib_ingest_base.intervals import event_fit, fit_report, mean_fit, subhourly_series
from envlib_ingest_base.quality import QUALITY_CODE, interval_worst_code
from envlib_ingest_base.resample import _freq_us, resample
from envlib_ingest_base.tsortho import build_and_publish, build_local, merge_dataset, update_and_publish

logger = logging.getLogger(__name__)

QUALITY_CODE_VAR = 'quality_code'
STOP_AFTER_FAILURES = 3  # consecutive failed fetches end the run (a dead server costs over a minute each)
ALARM_STORED_FRAC = 0.9  # the assessment's threshold
_H = np.timedelta64(1, 'h')


class SeriesRefused(Exception):  # noqa: N818 - a refusal, not an error
    """An adapter refuses one series at one site this run (a served unit that no longer matches config, say).
    The runner skips that series, alarms, and never counts it toward stopping the run."""


class SourceAccessDenied(Exception):  # noqa: N818
    """The source refused access (an HTTP 401, say). Every later request would fail the same way, so the run
    stops at once with its own alarm, rather than after a run of ordinary failures."""


class Adapter(Protocol):
    """What a source system must provide. ``key`` is a ``config.SERIES`` key; refs are text."""

    def stations(self, key) -> dict:
        """``{ref: {'lon', 'lat', 'name', ...}}`` for every usable site serving the series."""

    def fetch(self, key, ref, start, end) -> tuple:
        """Raw readings in ``[start, end]`` (UTC): ``(times, values, quality_codes)``, in the envlib unit."""

    def check(self, key, refs) -> dict:
        """The daily measurement check: ``{ref: reason}`` for each site that no longer matches config."""

    def record(self, key, ref, start=None, end=None) -> tuple:
        """A station's stored record (the raw cache), for ``backfill``: ``(times, values, quality_codes)``."""


def _now() -> np.datetime64:
    return np.datetime64(datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None), 'us')


def _floor_hour(t) -> np.datetime64:
    return np.datetime64(t, 'h').astype('datetime64[us]')


def _slot_s(config, key, ref):
    s = getattr(config, 'SLOTS', {}).get(key, {}).get(ref)
    return None if s is None else int(s)


LOGGING_MODES = ('slot', 'events')


def _event_gap(config, key, cfg=None):
    """The event-sum gap of series ``key`` when it is declared ``'logging': 'events'``, else None: dataset ``cfg``'s
    own ``max_gap`` when it declares one, else the series' (``SERIES[key]['max_gap']``). The one place an event series
    is judged, so every path that sums one (values, alarms, ``check``, start-up) refuses the same configurations:
    events on a series whose statistic is not ``sum``; no ``max_gap``; a ``max_gap`` longer than ``LEAD_HOURS`` (a
    window's first alive segment must start inside the fetch); ``SLOTS`` for the series (a slot belongs to slot
    logging); a dataset ``max_gap`` on a slot series or on an hourly-or-longer dataset; and a subhourly dataset built
    from it without its own ``max_gap``, or with one longer than its interval. A council-made total inside an event
    record is left out only when it ends a silence longer than ``max_gap`` (``resample``), so a subhourly dataset
    needs a ``max_gap`` no longer than its interval (plan mdc-gaps-plan-1, finding 2; review wcrc-names-plan-1)."""
    s = getattr(config, 'SERIES', {}).get(key, {})  # a series config does not list logs by slot (today's rule)
    mode = s.get('logging', 'slot')
    if mode not in LOGGING_MODES:
        msg = f'series {key!r}: logging {mode!r} is not one of {LOGGING_MODES}'
        raise ValueError(msg)
    if mode == 'slot' and 'max_gap' in s:  # a misspelt 'logging' key would otherwise sum tips by slot, silently
        msg = f"series {key!r}: max_gap belongs to logging 'events', but the series logs by slot (is 'logging' set?)"
        raise ValueError(msg)
    mine = {n: c for n, c in (getattr(config, 'DATASETS', None) or {}).items() if c['series'] == key}
    if mode == 'slot':
        with_gap = sorted(n for n, c in mine.items() if 'max_gap' in c)
        if with_gap:
            msg = f"series {key!r} logs by slot: dataset(s) {with_gap} take no max_gap (it belongs to logging 'events')"
            raise ValueError(msg)
        return None
    if s.get('statistic') != 'sum':
        msg = f"series {key!r}: logging 'events' is a sum of tips; its statistic is {s.get('statistic')!r}"
        raise ValueError(msg)
    gap = s.get('max_gap')
    if gap is None:
        msg = f"series {key!r}: logging 'events' needs max_gap (the longest silence that is still a live logger)"
        raise ValueError(msg)
    gap_us = _freq_us(gap)
    if gap_us > int(config.LEAD_HOURS) * _freq_us('1h'):
        msg = f'series {key!r}: max_gap {gap!r} is longer than LEAD_HOURS={config.LEAD_HOURS}'
        raise ValueError(msg)
    if getattr(config, 'SLOTS', {}).get(key):
        msg = f"series {key!r}: logging 'events' takes no SLOTS (config.SLOTS[{key!r}] is set)"
        raise ValueError(msg)
    for name, c in sorted(mine.items()):
        f_us = _freq_us_of(c)
        own = c.get('max_gap')
        if f_us >= _freq_us('1h'):
            if own is not None:
                msg = (f'dataset {name!r}: a max_gap of its own is for a subhourly dataset fed by an event series; an '
                       "hourly-or-longer one takes the series' max_gap")  # fmt: skip
                raise ValueError(msg)
            continue
        if own is None:
            msg = (f"series {key!r}: logging 'events' feeds subhourly dataset {name!r}, which needs its own max_gap, "
                   'no longer than its interval (a council-made total would otherwise be stored whole in one interval)')
            raise ValueError(msg)
        if _freq_us(own) > f_us:
            msg = f'dataset {name!r}: max_gap {own!r} is longer than its interval'
            raise ValueError(msg)
    if cfg is not None and cfg.get('max_gap') is not None:
        return cfg['max_gap']
    return gap


def all_stations(config, adapter, name) -> list:
    """``backfill --stations all`` (0.12.0): a subhourly dataset's table, or every usable site of an hourly dataset's
    series (the adapter's ``stations``), sorted. It retires the per-council backfill scripts."""
    cfg = config.DATASETS[name]
    table = cfg.get('stations')
    return sorted(table) if table is not None else sorted(adapter.stations(cfg['series']))


def _config_problems(adapter, keys) -> list:
    """The adapter's optional ``config_problems(key)`` (0.12.0): config naming what the source no longer lists (a
    Hilltop ``site_factors`` SiteID gone from the SiteList). ``update`` alarms on each and carries on; ``check``
    refuses."""
    fn = getattr(adapter, 'config_problems', None)
    return [] if fn is None else [p for k in keys for p in fn(k)]


def validate_config(config) -> None:
    """Start-up refusals that need no request: every series' logging declaration (``_event_gap``)."""
    for key in getattr(config, 'SERIES', {}):
        _event_gap(config, key)


def _freq_us_of(cfg) -> int:
    return int(frequency_entry(cfg['metadata']['frequency_interval'])['seconds']) * 1_000_000


def _floor(t, f_us) -> np.datetime64:
    """``t`` rounded down to the interval grid."""
    return np.datetime64((int(np.datetime64(t, 'us').astype('int64')) // f_us) * f_us, 'us')


def _ceil(t, f_us) -> np.datetime64:
    """``t`` rounded up to the interval grid."""
    i = int(np.datetime64(t, 'us').astype('int64'))
    return np.datetime64(-(-i // f_us) * f_us, 'us')


def _window_hours(config, window_h: int) -> int:
    """The hours a run publishes: ``window_h``, capped by the source's reach (``config.SOURCE_REACH_HOURS``,
    optional). A source that serves only its last N hours (FENZ: 24) is read from at most ``N - 1`` hours before
    ``floor_hour(now)``, and the publish start moves with the raw start, ``LEAD_HOURS`` after it. Clamping the
    raw start alone is not enough: the first published interval would then be computed from the source's
    truncated first readings and could replace a complete stored value (plan fenz-plan-1, both arms)."""
    reach = getattr(config, 'SOURCE_REACH_HOURS', None)
    if reach is None:
        return int(window_h)
    cap = int(reach) - 1 - int(config.LEAD_HOURS)
    if cap < 1:
        msg = f'SOURCE_REACH_HOURS={reach} leaves no window after LEAD_HOURS={config.LEAD_HOURS} and a 1 h margin'
        raise ValueError(msg)
    return min(int(window_h), cap)


def _reach_limited(config, window_h: int) -> bool:
    return _window_hours(config, window_h) < int(window_h)


def _accepted(config, name, series: dict) -> dict:
    """THE OPERATOR GUARD: with ``config.ACCEPTED_SUFFIXES`` set, every ref a run writes must end in
    ``_<suffix>`` for one of them, or be listed in ``config.ACCEPTED_REFS`` (reviewed exceptions, e.g. a
    retired ref from before a source added suffixes). Any other ref is dropped before the write, with an alarm;
    the rest merge, so one misfiled station never stops every station's data (code review fenz-code-1). A
    catalogue's licence policy judges a dataset's licence, never its stations, so a misfiled station needs this."""
    acc = getattr(config, 'ACCEPTED_SUFFIXES', None)
    if acc is None:
        return series
    extra = getattr(config, 'ACCEPTED_REFS', ())
    for label, val in (('ACCEPTED_SUFFIXES', acc), ('ACCEPTED_REFS', extra)):
        if isinstance(val, str) or not all(isinstance(x, str) and x for x in val):
            msg = f'config.{label} must be a tuple of non-empty strings, not {val!r}'
            raise TypeError(msg)
    extra = set(extra)
    bad = sorted(str(r) for r in series if str(r) not in extra and not any(str(r).endswith('_' + x) for x in acc))
    for ref in bad:
        _alarm('operator-guard', ref, f'{name}: ref without an accepted suffix {tuple(acc)}; dropped before the write')
    return {r: v for r, v in series.items() if str(r) not in bad}


def _report_clashes(name, report):
    """Refs the merge refused because another station_ref is stored at their location (``on_clash='skip'``)."""
    for ref, stored, sid in report.get('clashed', []):
        _alarm('station-ref-clash', ref, f'{name}: refused: station_id {sid} is stored under ref {stored!r} '
                                         '(a renamed source id? map it, or correct the coordinates)')  # fmt: skip


def _station_start(cfg, ref):
    """A subhourly station's confirmed start (its table's ``start``), or None."""
    table = cfg.get('stations')
    st = None if table is None else (table.get(ref) or {}).get('start')
    return None if st is None else np.datetime64(st, 'us')


def dataset_values(config, cfg, ref, t, v, q, *, start=None, window_start=None, strict=False):
    """One station's values for one dataset from its raw readings: ``(times, values[, extras])`` or None.

    ``statistic`` and ``frequency_interval`` come from the dataset's metadata (never restated). A sum is
    marked at the station's slot through the subhourly path, so its hourly and subhourly values follow one
    rule. Each value's quality code is the worst among its contributing readings (``quality.py``).
    ``start`` drops the readings before it and the outputs before the first whole interval at or after it
    (so a start inside an interval never stores a partial one). ``strict`` raises on an unranked or missing
    quality code (supervised backfills); otherwise such codes drop out and are logged.
    """
    meta = cfg['metadata']
    stat, freq = meta['aggregation_statistic'], meta['frequency_interval']
    t = np.asarray(t).astype('datetime64[us]')
    v = np.asarray(v, dtype='float64')
    q = np.asarray(q, dtype='float64')
    if start is not None:
        keep = t >= np.datetime64(start, 'us')
        t, v, q = t[keep], v[keep], q[keep]
    if t.size == 0:
        return None
    vals = _values(config, cfg, ref, t, v, q, stat, freq, window_start, strict)
    if start is not None:
        vals = _trim(vals, _ceil(start, _freq_us_of(cfg)))
    return _trim_after_last(vals, t[-1], stat, _freq_us_of(cfg))


def _trim_after_last(vals, t_last, stat, f_us):
    """No stored interval ends after the station's last reading (plan fenz-plan-1, F4b). A station that is
    late at fetch time would otherwise store its still-filling newest interval: five of six readings pass the
    coverage rule, so a 50-minute mean or a rain total short by one slot, kept until a later run replaces it
    (forever, if the station then stops). A point is the reading at its label, so it is never partial."""
    if vals is None or stat == 'point':
        return vals
    return _trim(
        vals,
        np.datetime64('1700-01-01', 'us'),
        np.datetime64(int(np.datetime64(t_last, 'us').astype('int64')) - f_us + 1, 'us'),
    )


def _values(config, cfg, ref, t, v, q, stat, freq, window_start, strict):
    gap = _event_gap(config, cfg['series'], cfg)
    if gap is not None:  # an event logger (tips and heartbeats): no slot, no markers
        times, values = resample(t, v, statistic=stat, freq=freq, max_gap=gap, events=True)
        if times.size == 0:
            return None
        if not cfg.get('quality_code'):
            return times, values
        codes = interval_worst_code(t, q, times, freq, statistic=stat, strict=strict, max_gap=gap, events=True)
        return times, values, {QUALITY_CODE_VAR: codes}
    if stat == 'mean':
        times, values = resample(t, v, statistic='mean', freq=freq)
    else:
        slot = _slot_s(config, cfg['series'], ref)
        times, values = subhourly_series(t, v, statistic=stat, freq=freq, slot=None if slot is None else
                                         np.timedelta64(slot, 's'), window_start=window_start)  # fmt: skip
    if times.size == 0:
        return None
    if not cfg.get('quality_code'):
        return times, values
    codes = interval_worst_code(t, q, times, freq, statistic=stat, strict=strict)
    return times, values, {QUALITY_CODE_VAR: codes}


def _trim(vals, lo, hi=None):
    """Keep outputs labelled at or after ``lo`` and, when given, before ``hi``."""
    if vals is None:
        return None
    keep = vals[0] >= np.datetime64(lo, 'us')
    if hi is not None:
        keep &= vals[0] < np.datetime64(hi, 'us')
    if not keep.any():
        return None
    out = (vals[0][keep], vals[1][keep])
    if len(vals) > 2:  # noqa: PLR2004 - (times, values, extras)
        out += ({k: a[keep] for k, a in vals[2].items()},)
    return out


def _alarm(name, ref, msg):
    """A station's logging no longer fits its dataset: a log line and one Sentry warning per station
    (fingerprinted, so repeats group into one issue that stays open until the config changes)."""
    logger.warning('%s %s: ALARM: %s', name, ref, msg)
    with sentry_sdk.new_scope() as scope:
        scope.fingerprint = ['station-fit', name, str(ref)]
        sentry_sdk.capture_message(f'{name} {ref}: {msg}', level='warning')


def fit_alarm(config, cfg, ref, t, v, window_start):
    """The subhourly alarm (plan 2): for a sum or a point, ``fit_report`` finds a reading that straddles
    an interval or a fall in the stored share; for a mean, the window's modal logging interval is coarser
    than the dataset's interval. Returns the message, or None."""
    meta = cfg['metadata']
    stat, freq = meta['aggregation_statistic'], meta['frequency_interval']
    gap = _event_gap(config, cfg['series'], cfg)
    if gap is not None:
        if _freq_us_of(cfg) >= _freq_us('1h'):
            return None  # an hourly event dataset has no station table to fall out of
        # tips are instants, so nothing straddles: the signal is a heartbeat no longer fine enough for the interval
        # (intervals.event_fit, the assessment's rule), measured up to the last reading
        r = event_fit(t, v, freq=freq, max_gap=gap, live_gap=_event_gap(config, cfg['series']))
        if r['stored_frac'] is not None and r['stored_frac'] < ALARM_STORED_FRAC:
            return (f'stored share {r["stored_frac"]:.2f} below {ALARM_STORED_FRAC} (the heartbeat no longer fits '
                    f'{freq}?)')  # fmt: skip
        return None
    slot = _slot_s(config, cfg['series'], ref)
    if stat == 'mean':
        # the mean's one fit rule (intervals.mean_fit, shared with the assessment): logging at or finer than the
        # dataset's interval (a change from 5-min to 10-min logging still fits a 10-min mean)
        fits, modal = mean_fit(t, np.timedelta64(_freq_us_of(cfg), 'us'))
        if fits is False:
            return f'logging every {modal:g} s, coarser than the dataset interval of {_freq_us_of(cfg) / 1e6:g} s'
        return None
    r = fit_report(t, v, statistic=stat, freq=freq, slot=None if slot is None else np.timedelta64(slot, 's'),
                   window_start=window_start)  # fmt: skip
    if (r['straddled'] or 0) > 0:
        return f'{r["straddled"]} interval(s) straddled (logging coarser than {freq}?)'
    if r['stored_frac'] is not None and r['stored_frac'] < ALARM_STORED_FRAC:
        return f'stored share {r["stored_frac"]:.2f} below {ALARM_STORED_FRAC}'
    return None


def _assert_within_horizon(name, series, now, window_h, margin_h):
    """THE BLAST-RADIUS GUARD (as ECan's): an automated run never writes further back than its own window
    plus a margin."""
    if not series:
        return
    horizon = now - np.timedelta64(int(window_h + margin_h), 'h')
    oldest = min(s[0].min() for s in series.values())
    if oldest < horizon:
        msg = f'{name}: ABORT - incoming data reaches {oldest}, older than the {window_h + margin_h} h horizon'
        raise RuntimeError(msg)


def _refs(cfg, stations):
    table = cfg.get('stations')
    return sorted(stations) if table is None else sorted(r for r in table if r in stations)


class Fetcher:
    """Fetches each (series, ref) once per run, and stops the run after a run of failing SITES.

    The stop counts distinct sites in a row (``stop_after``, default ``STOP_AFTER_FAILURES``; a config may set
    ``STOP_AFTER_FAILURES``): a dead site serving several series is one failure, not one per series. A
    ``SeriesRefused`` is skipped with an alarm and never counts. A ``SourceAccessDenied`` stops the run at once.
    ``stopped`` tells the caller that every later dataset would fail too."""

    def __init__(self, adapter, stop_after=STOP_AFTER_FAILURES):
        self.adapter = adapter
        self.stop_after = int(stop_after)
        self.cache = {}
        self.failures = 0  # distinct sites failing in a row, within one dataset
        self._streak = set()
        self.stopped = False
        self.refused = {}  # series key -> [(ref, reason)], alarmed once per series per run

    def begin_dataset(self):
        """The streak is per dataset: sites that failed in an earlier dataset's series do not carry over."""
        self.failures = 0
        self._streak.clear()

    def report_refusals(self):
        """One alarm per refused series per run, naming its sites (not one per site)."""
        for key, items in sorted(self.refused.items()):
            refs = sorted({r for r, _ in items})
            _alarm(f'refused:{key}', '*', f'{len(refs)} site(s) refused: {items[0][1]} (e.g. {refs[:5]})')
        self.refused = {}

    def get(self, key, ref, start, end):
        k = (key, ref, start, end)
        if k not in self.cache:
            try:
                self.cache[k] = self.adapter.fetch(key, ref, start, end)
                self.failures = 0
                self._streak.clear()
            except SeriesRefused as e:  # this series at this site only; the site and the run go on
                logger.warning('%s %s: refused: %s', key, ref, e)
                self.refused.setdefault(key, []).append((ref, str(e)))
                self.cache[k] = None
            except SourceAccessDenied as e:
                self.stopped = True
                _access_alarm(e)
                msg = f'the source refused access ({key} {ref}): {e}; every later request would fail too'
                raise RuntimeError(msg) from e
            except Exception as e:  # a failed site is skipped; a run of them stops the run
                if ref not in self._streak:
                    self._streak.add(ref)
                    self.failures += 1
                logger.warning('%s %s: fetch failed: %s', key, ref, e)
                if self.failures >= self.stop_after:
                    self.stopped = True
                    msg = f'{self.failures} sites failed in a row; last: {key} {ref}: {e}'
                    raise RuntimeError(msg) from e
                self.cache[k] = None
        return self.cache[k]


def _adapter_alarms(adapter) -> list:
    """The adapter's queued alarms (optional method ``drain_alarms`` -> ``[(name, ref, message)]``, 0.13.0: the
    Hilltop adapter's measurement-name alarms)."""
    drain = getattr(adapter, 'drain_alarms', None)
    return list(drain()) if drain is not None else []


def _raise_adapter_alarms(adapter):
    for name, ref, msg in _adapter_alarms(adapter):
        _alarm(name, ref, msg)


def _access_alarm(e):
    with sentry_sdk.new_scope() as scope:
        scope.fingerprint = ['source-access-denied']
        sentry_sdk.capture_message(f'source refused access: {e}', level='error')


def _fetcher(config, adapter):
    return Fetcher(adapter, getattr(config, 'STOP_AFTER_FAILURES', STOP_AFTER_FAILURES))


def _series_for(config, name, cfg, refs, fetcher, raw_start, end, pub_start, *, alarms=True):
    series = {}
    for ref in refs:
        raw = fetcher.get(cfg['series'], ref, raw_start, end)
        if raw is None or np.asarray(raw[0]).size == 0:
            continue
        t, v, q = raw
        vals = _trim(dataset_values(config, cfg, ref, t, v, q, start=_station_start(cfg, ref), window_start=raw_start),
                     pub_start)  # fmt: skip
        if alarms and cfg.get('stations') is not None and np.asarray(t).size >= 2:  # noqa: PLR2004
            msg = fit_alarm(config, cfg, ref, np.asarray(t).astype('datetime64[us]'), np.asarray(v, 'float64'),
                            raw_start)  # fmt: skip
            if msg:
                _alarm(name, ref, msg)
        if vals is not None:
            series[ref] = vals
    return series


def update(config, adapter, publisher, *, now=None) -> list:
    """The cron. Returns the names of the datasets that failed (each is reported to Sentry)."""
    now = _now() if now is None else np.datetime64(now, 'us')
    deep = int(str(now)[11:13]) == config.DEEP_UTC_HOUR
    window_h = _window_hours(config, config.DEEP_DAYS * 24 if deep else config.UPDATE_HOURS)
    pub_start = _floor_hour(now) - np.timedelta64(window_h, 'h')
    raw_start = pub_start - np.timedelta64(config.LEAD_HOURS, 'h')
    keys = sorted({cfg['series'] for cfg in config.DATASETS.values()})
    try:
        stations = {k: adapter.stations(k) for k in keys}
    except SourceAccessDenied as e:  # the site list is every run's first request
        _access_alarm(e)
        logger.exception('the source refused access to its site list; every dataset fails this run')
        return list(config.DATASETS)
    for problem in _config_problems(adapter, keys):  # an alarm each, never a stop (`check` refuses them)
        _alarm('config', 'config', problem)
    _raise_adapter_alarms(adapter)
    if deep:
        for k in keys:
            try:
                refused = adapter.check(k, sorted(stations[k]))
            except Exception as e:  # a failed check skips the check, never the run (plan 2 review)
                logger.warning('%s: the measurement check failed and was skipped this run: %s', k, e)
                refused = {}
            served = set(stations[k])  # the site list as served, before any refusal
            for ref, why in refused.items():
                # refused for THIS run only: the next run fetches it again (persistent refusal is backlog,
                # OPEN_WORK "Verify each fetch's unit"), so it is reported for a human to act on
                _alarm(f'check:{k}', ref, f'refused by the measurement check: {why}')
                stations[k].pop(ref, None)
            for name, cfg in config.DATASETS.items():
                if cfg['series'] == k and cfg.get('stations') is not None:
                    missing = sorted(set(stations[k]) - set(cfg['stations']))
                    if missing:
                        logger.info('%s: usable sites not in its station table: %s', name, missing)
                    gone = sorted(set(cfg['stations']) - served)
                    if gone:
                        logger.warning('%s: station table refs no longer usable in the site list: %s', name, gone)
        _raise_adapter_alarms(adapter)
    logger.info('%s run: publishing from %s (raw from %s)', 'DEEP' if deep else 'UPDATE', pub_start, raw_start)
    fetcher = _fetcher(config, adapter)
    failed = []
    names = list(config.DATASETS)
    for i, name in enumerate(names):
        fetcher.begin_dataset()
        try:
            _update_dataset(config, name, config.DATASETS[name], stations[config.DATASETS[name]['series']], fetcher,
                            publisher, now, window_h, raw_start, pub_start, deep)  # fmt: skip
        except Exception:  # one alert per failed dataset; the others still run
            logger.exception('%s: FAILED', name)
            sentry_sdk.capture_exception()
            failed.append(name)
            if fetcher.stopped:  # the server is down or refusing: every LATER dataset would fail too
                failed += names[i + 1 :]
                break
    fetcher.report_refusals()
    _raise_adapter_alarms(adapter)  # 0.14.0: alarms raised while fetching (a Hilltop site stamping ahead)
    return failed


def _update_dataset(config, name, cfg, stations, fetcher, publisher, now, window_h, raw_start, pub_start, deep):
    if not publisher.exists(cfg):
        msg = f'{name}: the remote does not exist; run `create --dataset {name}` (the cron never creates)'
        raise RuntimeError(msg)
    refs = _refs(cfg, stations)
    # an event gauge's heartbeats can arrive hours late, which an hourly window cannot tell from a coarser heartbeat, so
    # its fit is judged on the daily run only (0.18.0). A mean's stays hourly: over DEEP_DAYS its modal logging interval
    # would take most of a week to change
    alarms = deep or _event_gap(config, cfg['series']) is None
    series = _series_for(config, name, cfg, refs, fetcher, raw_start, now, pub_start, alarms=alarms)
    if not series:
        msg = f'{name}: 0 of {len(refs)} stations returned data this run'
        raise RuntimeError(msg)
    _assert_within_horizon(name, series, now, window_h + config.LEAD_HOURS, config.HORIZON_MARGIN_HOURS)
    series = _accepted(config, name, series)
    if not series:
        msg = f'{name}: every station with data was refused by the operator guard'
        raise RuntimeError(msg)
    report = publisher.update(cfg, {r: stations[r] for r in series}, series, lease=config.LOCK_LEASE, on_clash='skip')
    _report_clashes(name, report)
    gap = report.get('gap_steps', 0)
    logger.info('%s: %d stations merged; %s', name, len(series), report)
    if gap:
        step_h = frequency_entry(cfg['metadata']['frequency_interval'])['seconds'] / 3600
        deep_h = _window_hours(config, config.DEEP_DAYS * 24)
        if gap * step_h + window_h > deep_h:
            if _reach_limited(config, config.DEEP_DAYS * 24):
                msg = (
                    f'{name}: a {gap * step_h:.0f} h hole lies beyond the source reach '
                    f'({config.SOURCE_REACH_HOURS} h): unrecoverable from this source'
                )
            else:
                msg = f'{name}: a {gap * step_h:.0f} h hole lies behind this window; run a supervised backfill for it'
            raise RuntimeError(msg)
        logger.warning('%s: %.0f h hole behind this window; refetching %d days to heal', name, gap * step_h,
                       config.DEEP_DAYS)  # fmt: skip
        heal_pub = _floor_hour(now) - np.timedelta64(deep_h, 'h')
        heal_raw = heal_pub - np.timedelta64(config.LEAD_HOURS, 'h')
        heal = _series_for(config, name, cfg, refs, fetcher, heal_raw, now, heal_pub, alarms=False)
        _assert_within_horizon(name, heal, now, deep_h + config.LEAD_HOURS, config.HORIZON_MARGIN_HOURS)
        heal = _accepted(config, name, heal)
        if heal:
            _report_clashes(name, publisher.update(cfg, {r: stations[r] for r in heal}, heal, lease=config.LOCK_LEASE,
                                                   on_clash='skip'))  # fmt: skip


def create(config, adapter, publisher, name, *, now=None, fetcher=None, stations=None):
    """The first publish of one dataset, from the last ``DEEP_DAYS``. Pass one ``fetcher`` (and the
    ``stations`` per series) to several calls so that each series is fetched once (``create_all``)."""
    cfg = config.DATASETS[name]
    if publisher.exists(cfg):
        msg = f'{name}: the remote already exists; `create` publishes a new dataset only'
        raise RuntimeError(msg)
    now = _now() if now is None else np.datetime64(now, 'us')
    pub_start = _floor_hour(now) - np.timedelta64(_window_hours(config, config.DEEP_DAYS * 24), 'h')
    raw_start = pub_start - np.timedelta64(config.LEAD_HOURS, 'h')
    st = adapter.stations(cfg['series']) if stations is None else stations[cfg['series']]
    fetcher = _fetcher(config, adapter) if fetcher is None else fetcher
    series = _series_for(config, name, cfg, _refs(cfg, st), fetcher, raw_start, now, pub_start)
    if not series:
        msg = f'{name}: no station returned data; nothing to create'
        raise RuntimeError(msg)
    series = _accepted(config, name, series)
    if not series:
        msg = f'{name}: every station with data was refused by the operator guard; nothing to create'
        raise RuntimeError(msg)
    logger.info('%s: creating with %d stations from %s', name, len(series), pub_start)
    out = publisher.create(cfg, {r: st[r] for r in series}, series)
    first = publisher.first_stamp(cfg)
    logger.info('%s: first stamp %s: pass it as --end to every history backfill of this dataset', name,
                str(first)[:19])  # fmt: skip
    return out


def create_all(config, adapter, publisher, *, now=None) -> list:
    """``create`` every dataset whose remote is missing, fetching each series once. Returns the names created."""
    now = _now() if now is None else np.datetime64(now, 'us')
    todo = [n for n, cfg in config.DATASETS.items() if not publisher.exists(cfg)]
    keys = sorted({config.DATASETS[n]['series'] for n in todo})
    stations = {k: adapter.stations(k) for k in keys}
    fetcher = _fetcher(config, adapter)
    for name in todo:
        create(config, adapter, publisher, name, now=now, fetcher=fetcher, stations=stations)
    return todo


_ISO_UTC = re.compile(r'\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?Z?')


def _history_end(name, end):
    """Every backfill names its ``end`` (0.11.1). The old default, the dataset's first stored stamp, moved back with
    the first backfill, so every later batch and the recomputed step after an as-given one stored nothing and
    reported success (plan review fenz-step3-plan-1). Pass the dataset's first stamp at create to backfill history
    only, or a later instant to repair a hole on purpose."""
    if end is None:
        msg = (f'{name}: a backfill needs an explicit end (--end); for history only, pass the first stamp the dataset '
               'held at create (logged by `create`)')  # fmt: skip
        raise ValueError(msg)
    if isinstance(end, str):
        # an ISO date-time in UTC only: numpy reads '20261130' as the year 20261130 and '2025-01' as a month, and a
        # backfill to the wrong end stores partial history without a word (code review fenz-step3-code-1)
        if not _ISO_UTC.fullmatch(end):
            msg = f'{name}: --end {end!r} is not an ISO date or date-time in UTC (YYYY-MM-DD[THH:MM[:SS]][Z])'
            raise ValueError(msg)
        end = end.removesuffix('Z')
    return np.datetime64(end, 'us')


def _merge_history(config, publisher, name, cfg, stations, series, skipped, lease, how):
    for ref, why in skipped.items():
        logger.warning('%s %s: skipped: %s', name, ref, why)
    series = _accepted(config, name, series)
    if not series:
        return {'merged': 0, 'skipped': skipped}
    report = publisher.update(cfg, {r: stations[r] for r in series}, series, lease=lease, allow_prepend=True,
                              fill_only=True, on_clash='skip')  # fmt: skip
    _report_clashes(name, report)
    logger.info('%s: backfilled %d stations%s; %s', name, len(series), how, report)
    return {'merged': len(series), 'skipped': skipped, 'report': report}


def backfill(config, adapter, publisher, name, refs, *, start=None, end=None, lease=None) -> dict:
    """Supervised: merge stations' stored records into the live dataset (history and holes only).

    A subhourly dataset takes each station's record from its confirmed ``start`` in the station table; a
    station without one is refused. A station with an empty record, or whose record cannot be read, is skipped
    and named; the others merge. ``start``/``end`` bound a batch: only whole intervals inside ``[start, end)``
    are stored, computed from readings with a head start and a lag, so batches meet without a seam (except
    where an outage longer than the lead begins just before ``end``: the last-reading rule then trims one
    interval from the earlier batch). ``end`` is required (0.11.1): the dataset's first stamp at create for history
    only. Quality codes are strict: an unranked code raises.
    """
    cfg = config.DATASETS[name]
    if not publisher.exists(cfg):
        msg = f'{name}: the remote does not exist; `create` it first'
        raise RuntimeError(msg)
    end = _history_end(name, end)
    stations = _backfill_stations(adapter, cfg['series'])
    table = cfg.get('stations')
    f_us = _freq_us_of(cfg)
    lead = np.timedelta64(config.LEAD_HOURS, 'h')
    lo = np.datetime64('1700-01-01', 'us') if start is None else _floor(start, f_us)
    hi = _floor(end, f_us)
    series, skipped = {}, {}
    for ref in refs:
        if ref not in stations:
            skipped[ref] = 'not a live or retired site'
            continue
        cut = _station_start(cfg, ref)  # readings before a confirmed start are unfit: never read
        if table is not None and cut is None:
            skipped[ref] = 'no confirmed start in the station table'
            continue
        # a dated batch reads a head start before --start and a lag after --end, then keeps whole intervals
        # only, so a seam between batches stores what one whole-record build stores
        read_from = None if start is None else np.datetime64(start, 'us') - lead
        if cut is not None:
            read_from = cut if read_from is None else max(read_from, cut)
        try:
            t, v, q = adapter.record(cfg['series'], ref, start=read_from, end=end + lead)
        except Exception as e:  # one unreadable record must not abort the batch
            skipped[ref] = f'record failed: {type(e).__name__}: {e}'
            continue
        # the interval holding --start is whole (the head start reads before it), so it belongs to this batch;
        # the one holding --end is not (it belongs to the next batch, whose head start covers it)
        vals = _trim(dataset_values(config, cfg, ref, t, v, q, start=cut, strict=True), lo, hi)
        if vals is None:
            skipped[ref] = 'empty record'
            continue
        series[ref] = vals
    return _merge_history(config, publisher, name, cfg, stations, series, skipped, lease, '')


def _backfill_stations(adapter, key) -> dict:
    """The live site list, plus the adapter's retired stations (``retired_stations(key)``, optional): sites a
    source no longer serves whose history its record store still holds. An adapter must never list a ref as
    both (``FenzAdapter`` refuses it)."""
    retired = getattr(adapter, 'retired_stations', None)
    live = adapter.stations(key)
    old = retired(key) if callable(retired) else {}
    both = sorted(set(old) & set(live))
    if both:
        msg = f'refs both retired and live: {both}; a live station must not read a retired location'
        raise RuntimeError(msg)
    return {**old, **live}


def backfill_values(config, adapter, publisher, name, refs, *, start=None, end=None, lease=None) -> dict:
    """Supervised: merge values a record store already holds AT THE DATASET'S INTERVAL (history computed
    elsewhere, such as a predecessor system's hourly product), as given: they skip ``dataset_values``.

    The adapter supplies them through ``record_values(name, ref, start=None, end=None) -> (times, values,
    frequency)``. It decides which values are fit (FENZ: tethys's hourly values from 2021, with outage hours
    removed, ending at the station's 10-min seam). The batch is refused when the adapter's ``frequency`` is not
    the dataset's interval. A station is skipped and named when its record cannot be read, holds a stamp off the
    grid or a duplicate stamp, or is outside the dataset's station table (whose confirmed ``start`` applies).
    Only labels in ``[floor(start), floor(end))`` are kept; ``end`` is required (0.11.1). The merge fills only
    what is missing. A dataset with quality codes is
    refused: as-given values carry none."""
    cfg = config.DATASETS[name]
    if cfg.get('quality_code'):
        msg = f'{name}: carries quality codes; as-given values have none, so this backfill is refused'
        raise RuntimeError(msg)
    if not publisher.exists(cfg):
        msg = f'{name}: the remote does not exist; `create` it first'
        raise RuntimeError(msg)
    end = _history_end(name, end)
    stations = _backfill_stations(adapter, cfg['series'])
    table = cfg.get('stations')
    f_us = _freq_us_of(cfg)
    freq = cfg['metadata']['frequency_interval']
    lo = None if start is None else _floor(start, f_us)
    hi = _floor(end, f_us)
    series, skipped = {}, {}
    for ref in refs:
        if ref not in stations:
            skipped[ref] = 'not a live or retired site'
            continue
        if table is not None and ref not in table:
            skipped[ref] = 'not in the dataset station table'
            continue
        try:
            t, v, their = adapter.record_values(name, ref, start=start, end=end)
        except Exception as e:  # one unreadable record must not abort the batch
            skipped[ref] = f'record failed: {type(e).__name__}: {e}'
            continue
        if int(frequency_entry(their)['seconds']) * 1_000_000 != f_us:
            msg = f'{name}: the adapter supplies {their!r} values, the dataset is {freq!r}; refused'
            raise RuntimeError(msg)
        t = np.asarray(t).astype('datetime64[us]')
        v = np.asarray(v, dtype='float64')
        off = t.astype('int64') % f_us
        if off.any():
            skipped[ref] = f'{int((off != 0).sum())} stamp(s) off the {freq} grid, e.g. {t[off != 0][0]}'
            continue
        if t.size != np.unique(t).size:
            skipped[ref] = f'{t.size - np.unique(t).size} duplicate stamp(s)'
            continue
        keep = ~np.isnan(v) & (t < hi)
        if lo is not None:
            keep &= t >= lo
        cut = _station_start(cfg, ref)
        if cut is not None:
            keep &= t >= _ceil(cut, f_us)
        if not keep.any():
            skipped[ref] = 'no values in the period'
            continue
        series[ref] = (t[keep], v[keep])
    return _merge_history(config, publisher, name, cfg, stations, series, skipped, lease, ' as given')


def check(config, adapter, *, now=None, publisher=None) -> dict:
    """A dry run: what an update would do now. It writes no data.

    With a ``publisher`` (0.12.0; ``main`` passes one): each dataset's config ``dataset_version_id`` beside the
    stored one (None until created; a difference means an update would refuse), and, for a ``CommonsPublisher``,
    the credential probe: one object written and deleted per dataset in the council's own bucket, so a key that
    cannot write fails here rather than at ``create``. ``--local`` probes nothing."""
    validate_config(config)
    now = _now() if now is None else np.datetime64(now, 'us')
    out = {'now': str(now), 'datasets': {}}
    if publisher is not None:
        for name, cfg in config.DATASETS.items():
            if hasattr(publisher, 'probe'):
                publisher.probe(cfg)
            want, stored = _config_version_id(cfg), publisher.stored_id(cfg)
            out.setdefault('ids', {})[name] = {'config': want, 'stored': stored,
                                               'matches': None if stored is None else stored == want}  # fmt: skip
    keys = sorted({cfg['series'] for cfg in config.DATASETS.values()})
    stations = {k: adapter.stations(k) for k in keys}
    problems = _config_problems(adapter, keys)
    if problems:  # updates only alarm on these; the dry run refuses, so config is corrected before a go-live
        raise ValueError('; '.join(problems))
    out['refused_by_check'] = {k: adapter.check(k, sorted(stations[k])) for k in keys}
    # the dry run reports the adapter's alarms (measurement names) instead of raising them
    out['adapter_alarms'] = [list(a) for a in _adapter_alarms(adapter)]
    for name, cfg in config.DATASETS.items():
        st = stations[cfg['series']]
        table = cfg.get('stations')
        out['datasets'][name] = {
            'stations': len(_refs(cfg, st)),
            'table_refs_not_in_site_list': [] if table is None else sorted(set(table) - set(st)),
            'usable_sites_not_in_table': [] if table is None else sorted(set(st) - set(table)),
        }
    return out


# --- publishing ------------------------------------------------------------------------------------------


def _build_kwargs(cfg):
    enc = cfg['encoding']
    # float64 by default: with float32, cfdb's offset-and-scale packing can round a value just below a half up
    # to the next unit (0.65749975 m at precision 3 and min -5 is stored as 0.658); float64 stores it correctly
    kw = {'variable': cfg['variable'], 'units': cfg['units'], 'standard_name': cfg.get('standard_name'),
          'precision': enc['precision'], 'min_value': enc['min_value'], 'max_value': enc['max_value'],
          'decoded_dtype': cfg.get('decoded_dtype', 'float64')}  # fmt: skip
    if cfg.get('quality_code'):
        kw['ancillary'] = {QUALITY_CODE_VAR: QUALITY_CODE}
    return kw


class CataloguePinError(ValueError):
    """The catalogue credentials name another catalogue than the one ``config.CATALOGUE`` pins."""


def _config_version_id(cfg) -> str:
    """The ``dataset_version_id`` config's metadata hashes to (as ``Metadata.to_dict`` stamps it).

    It validates config against envlib's vocabularies, as ``create`` always has. A known limit (code review
    fenz-step4-code-1, Mike: documented rather than handled): an envlib release that drops a term a live config uses
    makes every update of that repo refuse, loudly, until config is edited. It arrives only with an envlib release and
    a base-image rebuild, both deliberate."""
    return Metadata(**cfg['metadata']).to_dict()['envlib_dataset_version_id']


def _assert_stored_id(attrs, cfg):
    """THE STORED-ID CHECK (0.11.2): refuse to write into a dataset whose stamped ``dataset_version_id`` is not
    config's, so two configs sharing a file or a working cache (two owners, one directory) never merge into one
    dataset unnoticed (plan review fenz-step4-plan-1)."""
    want = _config_version_id(cfg)
    stored = attrs.get('envlib_dataset_version_id')
    if stored != want:
        msg = (f"{cfg['member_key']}: the stored dataset_version_id {stored!r} is not config's {want!r} (another "
               'dataset in this file or remote?); refusing to write')  # fmt: skip
        raise ValueError(msg)


def _assert_quality_setting(ds, cfg):
    """THE QUALITY-CODE CHECK (0.12.0): refuse to merge when config's ``quality_code`` setting disagrees with the
    stored dataset. Turned off in config for a dataset that has the variable, every later merge would store NaN codes
    beside new values, silently (plan review mdc-gaps-plan-1, finding 4)."""
    stored = QUALITY_CODE_VAR in ds
    if stored != bool(cfg.get('quality_code')):
        msg = (f"{cfg['member_key']}: config's quality_code is {bool(cfg.get('quality_code'))} but the stored dataset "
               f"{'has a' if stored else 'has no'} {QUALITY_CODE_VAR!r} variable; refusing to write")  # fmt: skip
        raise ValueError(msg)


class CommonsPublisher:
    """Publishes to a member bucket and a catalogue (ECan's pattern: data first, then the entry).

    ``catalogue_db_key`` (0.11.2): the one catalogue key these credentials may name (``config.CATALOGUE``'s
    ``db_key``). It is checked here too, where the connection is built, so a publisher built with the pin can never
    hold another catalogue's credentials. None keeps the default (no pin): a script that builds its own publisher
    without the pin bypasses it, which is why every script should use ``publisher(config, local)``."""

    def __init__(self, commons: dict, member: dict, data_dir, *, catalogue_db_key=None):
        if catalogue_db_key is not None and commons.get('db_key') != catalogue_db_key:
            msg = (f"the catalogue credentials name {commons.get('db_key')!r}, not the pinned {catalogue_db_key!r}; "
                   'refusing to publish')  # fmt: skip
            raise CataloguePinError(msg)
        self.commons, self.member, self.data_dir = commons, member, str(data_dir)
        self.catalogue_db_key = catalogue_db_key

    def _conn(self, creds, db_key, db_url=None):
        return ebooklet.S3Connection(access_key_id=creds['access_key_id'], access_key=creds['access_key'],
                                           bucket=creds['bucket'], endpoint_url=creds['endpoint_url'], db_key=db_key,
                                           db_url=db_url)  # fmt: skip

    def _member(self, cfg):
        # db_url is the public read URL. A private bucket has none (and one pointing into it would fail), so the
        # member toml says so explicitly: a public member that merely forgot db_url would register entries no
        # public reader can open.
        key = cfg['member_key']
        url = (self.member.get('db_url') or '').rstrip('/')  # 'https://.../envlib/' would give '.../envlib//key'
        if not url and self.member.get('private') is not True:
            msg = 'the member toml has no db_url; set `private = true` for a private bucket'
            raise ValueError(msg)
        return self._conn(self.member, f"{self.member['db_key']}/{key}", f'{url}/{key}' if url else None)

    def _cat_conn(self):
        return self._conn(self.commons, self.commons['db_key'])

    def _cat(self):
        cat_conn = self._cat_conn()
        return Catalogue(remotes=[cat_conn]), cat_conn

    def _work(self, cfg):
        return os.path.join(self.data_dir, f"{cfg['member_key']}.cfdb")

    def exists(self, cfg) -> bool:
        # a cleanly absent remote is False; any other failure (network, credentials) propagates
        return bool(ebooklet.fsck(self._member(cfg)).db_object_exists)

    def _assert_not_repointed(self, cat, cfg):
        """THE RE-POINT CHECK (0.11.2): refuse when the catalogue already lists this dataset_version_id with
        another bucket or db_key. envlib would replace that entry's remote without a word, so a second writer
        with the same identity (a later direct feed of the same stations) would flip the entry between two
        datasets (plan review fenz-step4-plan-1). ``register_from`` copies the same remote, so a transfer passes."""
        want, conn = _config_version_id(cfg), self._member(cfg).to_dict()
        for ref in cat.datasets:
            if ref.metadata.get('dataset_version_id') != want:
                continue
            stored = ref.entry.get('remote_conn') or {}
            if (stored.get('bucket'), stored.get('db_key')) != (conn.get('bucket'), conn.get('db_key')):
                msg = (f"{cfg['member_key']}: the catalogue lists {want} at {stored.get('bucket')}/"
                       f"{stored.get('db_key')}, not at this member's {conn.get('bucket')}/{conn.get('db_key')}; "
                       'refusing to re-point it')  # fmt: skip
                raise ValueError(msg)

    def create(self, cfg, stations, series):
        cat, cat_conn = self._cat()
        self._assert_not_repointed(cat, cfg)
        # not leased: a first publish can hold the lock longer than an update's lease
        return build_and_publish(cat, self._work(cfg), self._member(cfg), cat_conn, Metadata(**cfg['metadata']),
                                 stations, series, **_build_kwargs(cfg))  # fmt: skip

    def first_stamp(self, cfg):
        with cfdb.open_edataset(self._member(cfg), self._work(cfg), flag='r') as ds:
            return np.datetime64(np.asarray(ds['time'].data)[0], 'us')

    def update(self, cfg, stations, series, *, lease=None, allow_prepend=False, fill_only=False, on_clash='raise'):
        cat, cat_conn = self._cat()
        self._assert_not_repointed(cat, cfg)
        work = self._work(cfg)
        res = update_and_publish(cat, work, self._member(cfg), cat_conn, stations, series, variable=cfg['variable'],
                                 lock_lease=lease, allow_prepend=allow_prepend, fill_only=fill_only,
                                 on_clash=on_clash,
                                 check_attrs=lambda attrs: _assert_stored_id(attrs, cfg),
                                 check_dataset=lambda ds: _assert_quality_setting(ds, cfg))  # fmt: skip
        _prune(work)
        return res['merge']

    def stored_id(self, cfg):
        """The stored dataset's ``envlib_dataset_version_id``, or None when the remote does not exist (``check``).
        Read through a temporary working file, never the update's (``_work``), so a dry run leaves nothing a later
        merge would open (code review mdc-gaps-code-1, finding 12c)."""
        if not self.exists(cfg):
            return None
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, f"{cfg['member_key']}.cfdb")
            with cfdb.open_edataset(self._member(cfg), path, flag='r') as ds:
                return ds.attrs.get('envlib_dataset_version_id')

    def probe(self, cfg) -> None:
        """THE CREDENTIAL PROBE (0.12.0): ebooklet's write test on the member connection (one 1-byte object PUT and
        deleted inside the dataset's namespace, as every ebooklet write does first; opening the session only reads),
        so a member key that cannot write fails ``check``, not the first ``create``. Raises with the dataset and the
        bucket named, for a refused write and for an error on the way (a 403 on opening, a timeout). A key that can
        write but not delete reports not writable and leaves its probe object."""
        conn = self._member(cfg)
        where = f"bucket {self.member.get('bucket')!r} at {self.member.get('db_key')}/{cfg['member_key']}"
        try:
            session = conn.open('w')
            try:
                ok = bool(session.writable)
            finally:
                session.close()
        except Exception as e:
            msg = f"{cfg['member_key']}: the write probe failed on {where}: {e}"
            raise PermissionError(msg) from e
        if not ok:
            msg = (f"{cfg['member_key']}: the member key cannot write to bucket {self.member.get('bucket')!r} at "
                   f"{self.member.get('db_key')}/{cfg['member_key']!s} (ebooklet's write probe failed)")  # fmt: skip
            raise PermissionError(msg)


class LocalPublisher:
    """Keeps each dataset as a local cfdb file: for tests, and for a dry run against real data."""

    def __init__(self, data_dir):
        self.data_dir = str(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)  # it used to fail at the first write, after the whole fetch

    def path(self, cfg):
        return os.path.join(self.data_dir, f"{cfg['member_key']}.cfdb")

    def exists(self, cfg) -> bool:
        return os.path.exists(self.path(cfg))

    def create(self, cfg, stations, series):
        build_local(self.path(cfg), Metadata(**cfg['metadata']), stations, series, **_build_kwargs(cfg))
        return {'path': self.path(cfg)}

    def first_stamp(self, cfg):
        with open_dataset(self.path(cfg)) as ds:
            return np.datetime64(np.asarray(ds['time'].data)[0], 'us')

    def stored_id(self, cfg):
        """The local file's ``envlib_dataset_version_id``, or None when it does not exist."""
        if not self.exists(cfg):
            return None
        with open_dataset(self.path(cfg)) as ds:
            return ds.attrs.get('envlib_dataset_version_id')

    def update(
        self,
        cfg,
        stations,
        series,
        *,
        lease=None,  # noqa: ARG002 - the same signature as CommonsPublisher.update
        allow_prepend=False,
        fill_only=False,
        on_clash='raise',
    ):
        with open_dataset(self.path(cfg), flag='w') as ds:
            _assert_stored_id(ds.attrs, cfg)
            _assert_quality_setting(ds, cfg)
            return merge_dataset(ds, stations, series, variable=cfg['variable'], allow_prepend=allow_prepend,
                                 fill_only=fill_only, on_clash=on_clash)  # fmt: skip


def _prune(work):
    """Compact the local working file after a publish (ECan's _prune_local). Never fatal."""
    try:
        with open_dataset(work, flag='w') as ds:
            ds.prune()
    except Exception:  # the data is already published; a failed compaction leaves a large file, not a wrong one
        logger.warning('local prune of %s failed (harmless)', work, exc_info=True)


# --- the command line ------------------------------------------------------------------------------------


ENVLIB_FLOOR = (0, 2, 0)


def _assert_envlib():
    """envlib >= 0.2.0 at run time: older envlib has no catalogue licence policy and no ``LicenseRef-``
    licences, so a writer on it never checks what a catalogue accepts (plan fenz-plan-1). The floor is also in
    pyproject; this catches an environment that kept an older envlib."""
    m = re.match(r'(\d+)(?:\.(\d+))?(?:\.(\d+))?', envlib.__version__)
    have = tuple(int(x or 0) for x in m.groups()) if m else (0, 0, 0)
    if have < ENVLIB_FLOOR:
        msg = f'envlib {envlib.__version__} is older than {".".join(map(str, ENVLIB_FLOOR))}; upgrade it'
        raise RuntimeError(msg)


def _load_toml(env, default, section):
    path = os.environ.get(env, os.path.expanduser(default))
    with open(path, 'rb') as f:
        doc = tomllib.load(f)
    return doc[section], doc


_CATALOGUE_KEYS = ('env', 'toml', 'section', 'db_key')


def _catalogue_option(config):
    """``config.CATALOGUE`` checked, or None when the config doesn't set it (the commons default)."""
    opt = getattr(config, 'CATALOGUE', None)
    if opt is None:
        return None
    if not isinstance(opt, dict):
        msg = f'config.CATALOGUE must be a dict with {_CATALOGUE_KEYS}, not {opt!r}'
        raise TypeError(msg)
    missing = [k for k in _CATALOGUE_KEYS if not isinstance(opt.get(k), str) or not opt.get(k)]
    if missing:
        msg = f'config.CATALOGUE lacks {missing}: a repo that names its catalogue must also pin its db_key'
        raise ValueError(msg)
    return opt


def load_catalogue(config) -> dict:
    """The catalogue's write credentials (0.11.2).

    Without ``config.CATALOGUE``: the commons, from ``ENVLIB_COMMONS_TOML`` (default ``~/.envlib/commons.toml``),
    section ``[commons]``, as before. With it, ``{'env', 'toml', 'section', 'db_key'}``: the toml named by the
    environment variable ``env`` (default ``toml``), section ``section``, refused unless its ``db_key`` is the
    pinned ``db_key`` (``CataloguePinError``). A repo for a catalogue other than the commons pins it this way."""
    opt = _catalogue_option(config)
    if opt is None:
        return _load_toml('ENVLIB_COMMONS_TOML', '~/.envlib/commons.toml', 'commons')[0]
    creds, _ = _load_toml(opt['env'], opt['toml'], opt['section'])
    if creds.get('db_key') != opt['db_key']:
        msg = (f"the catalogue toml's db_key {creds.get('db_key')!r} is not the pinned {opt['db_key']!r} "
               f"(config.CATALOGUE); refusing to run")  # fmt: skip
        raise CataloguePinError(msg)
    return creds


def publisher(config, local=None):
    """The publisher every entry point uses (0.11.2): ``LocalPublisher(local)`` for a dry run, otherwise a
    ``CommonsPublisher`` on the catalogue of ``load_catalogue(config)`` (pinned to ``config.CATALOGUE``'s key
    when set) and the member bucket of ``ENVLIB_MEMBER_TOML`` (default ``config.MEMBER_TOML``). Its working
    files go in ``INGEST_DATA_DIR`` (default: the system temp directory)."""
    if local is not None:
        if not str(local).strip():
            msg = 'an empty --local directory: give a directory for a dry run, or no --local to publish'
            raise ValueError(msg)
        return LocalPublisher(local)
    catalogue = load_catalogue(config)
    member, _ = _load_toml('ENVLIB_MEMBER_TOML', config.MEMBER_TOML, 'member')
    data_dir = os.environ.get('INGEST_DATA_DIR', tempfile.gettempdir())
    os.makedirs(data_dir, exist_ok=True)
    opt = _catalogue_option(config)
    return CommonsPublisher(catalogue, member, data_dir, catalogue_db_key=opt['db_key'] if opt else None)


def member_publisher(config, local=None):
    """``check``'s publisher (0.12.0): ``LocalPublisher(local)``, or a ``CommonsPublisher`` with the member bucket
    only. The probe and the ids need no catalogue, so a dry run does not need the catalogue's credentials (0.11.3's
    ``check`` read neither; code review mdc-gaps-code-1, finding 12a)."""
    if local is not None:
        return publisher(config, local)
    member, _ = _load_toml('ENVLIB_MEMBER_TOML', config.MEMBER_TOML, 'member')
    data_dir = os.environ.get('INGEST_DATA_DIR', tempfile.gettempdir())
    return CommonsPublisher({}, member, data_dir)


def main(config, make_adapter, argv=None, *, preflight=None) -> int:
    """The council repo's entry point: ``sys.exit(runner.main(config, make_adapter))``.

    ``preflight`` (0.11.2): a repo's own start-up guards, called with the parsed arguments once Sentry is up and
    before any request, so a refusal (a ``SystemExit``, say) of a scheduled run is reported, not silent (code review
    fenz-step4-code-1).

    Credentials: the catalogue from ``load_catalogue(config)`` (the commons by default, or the catalogue pinned
    by ``config.CATALOGUE``), the member bucket from ``ENVLIB_MEMBER_TOML`` (default ``config.MEMBER_TOML``);
    both through ``publisher``. Sentry's DSN from ``SENTRY_DSN``, or the member toml's ``[sentry] dsn``.
    ``--local DIR`` publishes to local files instead (a dry run).
    """
    p = argparse.ArgumentParser(description="Keep a station source's datasets up to date on the envlib commons.")
    p.add_argument('command', choices=('update', 'create', 'backfill', 'check'), nargs='?', default='update')
    p.add_argument('--dataset')
    p.add_argument('--stations', help="comma-separated refs, or 'all' (backfill)")
    p.add_argument('--start')
    p.add_argument('--end')
    p.add_argument('--lease', type=int, help="the backfill session's lock lease, seconds")
    p.add_argument(
        '--as-given',
        action='store_true',
        help="backfill values the record store holds at the dataset's interval (backfill_values)",
    )
    p.add_argument('--local', help='publish to local cfdb files in this directory instead of the commons')
    args = p.parse_args(argv)
    if args.local is not None and not args.local.strip():
        p.error('--local needs a directory (an empty value would publish for real)')
    _assert_envlib()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', datefmt='%H:%M:%S')
    # a local dry run reads no member toml (0.13.0): it would be read only for the DSN, which --local ignores
    member_doc = {} if args.local is not None else _load_toml('ENVLIB_MEMBER_TOML', config.MEMBER_TOML, 'member')[1]
    # a local dry run (--local) and `check` never report: the DSN is production's
    dsn = None if (args.local is not None or args.command == 'check') else (os.environ.get('SENTRY_DSN') or
                                                                 member_doc.get('sentry', {}).get('dsn'))  # fmt: skip
    try:
        sentry_sdk.init(dsn=dsn, traces_sample_rate=0, integrations=[LoggingIntegration(event_level=None)])
    except Exception:  # a malformed DSN must never take the ingest down
        logger.warning('Sentry init failed; continuing without error reporting', exc_info=True)
    try:
        validate_config(config)  # the toolkit's own start-up refusals, reported like a repo's preflight
    except Exception as e:
        sentry_sdk.capture_exception(e)
        sentry_sdk.flush()
        raise
    if preflight is not None:
        try:
            preflight(args)
        except BaseException as e:  # a SystemExit too: a refused scheduled run must raise an alarm
            sentry_sdk.capture_exception(e)
            sentry_sdk.flush()
            raise
    adapter = make_adapter()
    if args.command == 'check':
        out = check(config, adapter, publisher=member_publisher(config, args.local))
        print(out)  # noqa: T201 - the command's output
        bad = sorted(n for n, i in out.get('ids', {}).items() if i['matches'] is False)
        if bad:
            logger.error('stored dataset ids differ from config (an update would refuse): %s', bad)
        return 1 if bad else 0
    pub = publisher(config, args.local)
    try:
        if args.command == 'update':
            failed = update(config, adapter, pub)
            if failed:
                logger.error('run finished with failures: %s', failed)
            return 1 if failed else 0
        if args.command == 'create':
            if args.dataset:
                create(config, adapter, pub, args.dataset)
            else:
                logger.info('created: %s', create_all(config, adapter, pub))
            return 0
        if not args.dataset:
            p.error('backfill needs --dataset')
        if args.dataset not in config.DATASETS:
            p.error(f'backfill: no dataset {args.dataset!r} in config ({sorted(config.DATASETS)})')
        refs = [r.strip() for r in (args.stations or '').split(',') if r.strip()]
        if refs == ['all']:
            refs = all_stations(config, adapter, args.dataset)
            logger.info('backfill %s: --stations all = %d stations', args.dataset, len(refs))
        if not refs:
            p.error('backfill needs --stations (refs, or all)')
        if not args.end:
            p.error('backfill needs --end (the first stamp the dataset held at create, for history only)')
        start = args.start
        if start is None and getattr(config, 'HISTORY_START', None):
            start = config.HISTORY_START
            logger.info('backfill %s: --start defaults to config.HISTORY_START %s', args.dataset, start)
        fn = backfill_values if args.as_given else backfill
        res = fn(config, adapter, pub, args.dataset, refs, start=start, end=args.end, lease=args.lease)
        print(res)  # noqa: T201 - the command's output
        return 0
    finally:
        sentry_sdk.flush()


if __name__ == '__main__':
    sys.exit('run through a council repo: runner.main(config, make_adapter)')
