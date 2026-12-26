"""Hilltop sources: station discovery, measurement checks, fetch and a resumable record cache.

Install with the extra: ``pip install envlib-ingest-base[hilltop]`` (it brings hilltop-py, which
brings pandas). The core toolkit stays pandas-free; this module is imported explicitly
(``from envlib_ingest_base import hilltop``) and never by the package ``__init__``.

What the adapter decides, and why:

- **Station identity.** ``station_ref`` is the council's ``SiteID``, stored as text. Hilltop
  fetches by ``SiteName``, which councils rename, so every run resolves SiteID to SiteName from
  one SiteList request. A site without a SiteID, or two sites sharing one, is refused: mixed or
  duplicate refs would break the join back to the council's records.
- **Raw text.** SiteList values are read with ``convert=False`` (hilltop-py >= 2.4.1), so
  identifiers keep their exact form and an Altitude such as ``7m`` is parsed here, not turned
  into a time of day.
- **Measurement checks.** A measurement is used only from a standard series (``StdSeries``) of type
  ``SimpleTimeSeries``, or ``Rain6`` for rain (``DATA_TYPES``, 0.17.0), whose ``Interpolation``
  matches the statistic (``Incremental`` for a sum, ``Instant`` for a mean or a point) and whose
  ``Units`` are in the unit table. Anything else refuses the site rather than storing values
  of the wrong kind or scale. At GDC, ``Flow`` resolves to the rated flow (``cumecs``), not ``Flow [Gauging Results]``.
- **Time.** Hilltop serves its loggers' stamps; the server's offset (NZST, ``+12:00``, at the
  councils so far) converts request windows to local time and the stamps back to UTC.
  ``TimeInterval`` includes both ends. A logger on another clock (WCRC: NZ local time) is named in
  ``SITE_CLOCKS`` and its readings put on true UTC by ``site_times`` (0.14.0); a reading in the
  future withholds its site for the run.
- **Errors.** With ``raise_errors=True`` hilltop-py raises the server's own text, for any
  ``<Error>`` and for a reply that is not a Hilltop document. Only GDC's whole wording ``No data
  from <date time> to <date time>`` means an empty window (an empty ``<Hilltop>`` reply too);
  every other text raises, because the texts for an unknown measurement vary from call to call.
- **The 100-year limit.** GDC serves only the last 100 years, and silently clips a window that
  straddles the limit, so the reachable start is computed (today - 100 years + 1 day), never read
  from an error.
- **The cache is not disposable.** The 100-year limit moves forward daily, so a cached old year
  can become the only copy. Pieces hold UTC stamps, values and quality codes.

Known limit: Hilltop marks some gaps with ``<Gap/>``, and hilltop-py drops the marker. A
``'mean'`` product then interpolates across a marked gap shorter than the gap rule's threshold.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import pathlib
import re
import socket
import tempfile
import urllib.parse

import numpy as np
import pandas as pd
import requests
from hilltoppy import Hilltop

logger = logging.getLogger(__name__)

# SiteType since 0.12.0, for site_rule (one request at GDC and at MDC on 2026-12-08 with and without it: every other
# field unchanged; GDC serves none, and MDC types 32 of its 108 bores, so MDC's rule still finds bores by name)
# SiteInfo's Comment is never asked for (0.19.0): councils keep people's contact details in it, and until then it was
# published as `station_comment` and saved in the site cache and the assessment.
SITE_PARAMETERS = ('SiteID', 'FirstSynonym', 'LawaSiteID', 'Altitude', 'DataLicense', 'RecordingAuthority1', 'SiteType')

# Server unit strings -> factor to the envlib unit, per envlib variable. Built from the strings
# GDC serves (m, cumecs) and those in the tethys Hilltop extractions (l/s, mm). An unknown unit
# refuses the site.
UNITS = {
    'streamflow': {'cumecs': 1.0, 'm3/sec': 1.0, 'm3/s': 1.0, 'm^3/s': 1.0, 'm³/s': 1.0, 'm³/sec': 1.0, 'l/s': 0.001},
    'gage_height': {'m': 1.0, 'metres': 1.0, 'mm': 0.001},
    'precipitation': {'mm': 1.0},
}

INTERPOLATION = {'sum': 'Incremental', 'mean': 'Instant', 'point': 'Instant'}

# The series a dataset may be built from (0.17.0; review hilltop-types-plan-1). hilltop-py >= 2.5.0 returns every type
# a server names, so both checks list what is allowed, not what is refused. Rain6 is how HRC serves its own rain: tips
# in mm (planning/hrc/README.md). Quality and check series are not data.
STANDARD_TSTYPES = ('StdSeries',)
DATA_TYPES = {'precipitation': ('SimpleTimeSeries', 'Rain6')}  # by envlib variable
DEFAULT_DATA_TYPES = ('SimpleTimeSeries',)

# the only server text that means 'no data in this window' (GDC: 'No data from  1-Jan-2030 00:00:00 to  2-Jan-2030
# 00:00:00'); matched whole, so 'No data from the database: ...' and every other text raise
NO_DATA = re.compile(
    r'No data from\s+\d{1,2}-[A-Za-z]{3}-\d{4} \d{2}:\d{2}:\d{2} to\s+\d{1,2}-[A-Za-z]{3}-\d{4} \d{2}:\d{2}:\d{2}'
)

REACHABLE_YEARS = 100

# adaptive request pieces: start at a month, double while small, halve while large
PIECE_START_DAYS = 31
PIECE_MIN_DAYS = 1
PIECE_MAX_DAYS = 366
PIECE_GROW_BELOW = 50_000
PIECE_SHRINK_ABOVE = 150_000

# a cached piece is final once it was fetched this long after its end (late-arriving data)
FINAL_AFTER = np.timedelta64(7, 'D')

_US = 'datetime64[us]'

# a series' recorded measurement with no reading for this long, while another of its names at the site has one, is
# reported by the daily check (review wcrc-names-plan-1, finding 8: inside the 7-day sweep, so a pin and a backfill
# from the cache heal the hole)
STALE_CHOICE_DAYS = 1

# Per-site logger clocks (0.14.0; review wcrc-clocks-plan-1). A zone's stamps are local time: its repeated hour (April)
# and skipped hour (September) are dropped, being ambiguous or impossible. CLOCK_ZONE_OFFSETS lists each zone's offsets
# in minutes, for the request window.
CLOCK_ZONES = ('Pacific/Auckland',)
CLOCK_ZONE_OFFSETS = {'Pacific/Auckland': (720, 780)}
CLOCK_OFFSET = re.compile(r'[+-]\d\d:\d\d')
# every request reaches this far past its end, so a reading stamped ahead of real time is seen (and a site an hour
# ahead delivers its newest hour)
REQUEST_AHEAD = np.timedelta64(2, 'h')
# a reading whose true UTC is later than this after the clock at fetch time is in the future: its site is withheld for
# the run (a gap heals; a value an hour late does not), and the adapter raises `clock:<series>`
FUTURE_TOLERANCE = np.timedelta64(10, 'm')
# the daily check's alarm on a MeasurementList `To` in the future covers clock-sized leads only: a `To` further ahead is
# a stray stamp, not a clock (ES's Waikaka Stream at Gore serves one reading at 2050-01-01), and is only logged; a fetch
# never requests that far, so it cannot withhold the site
MAX_CLOCK_LEAD = np.timedelta64(1, 'D')

# the commands that re-record a site's measurement name: `stations` writes the choice the last `assess` resolved, so
# `assess` comes between (review wcrc-names-code-1, finding 2)
RUNBOOK = '`hilltop_council cache --sites <SiteID>`, `assess` and `stations`'

# A deployment's route for every Hilltop request (0.16.0; plan and review nz-exit-plan-1): an HTTP proxy, such as the
# swarm's New Zealand exit (repo envlib-nz-exit), for servers that serve only New Zealand addresses. Read by
# HilltopSource itself, because most councils build their source in their own ingest.py; unset, requests go direct.
# Not HTTP_PROXY (Sentry follows it, so a dead exit would silence its own alarm), and not a name ending in _PROXY
# (Python's urllib reads any such variable as a proxy setting).
VIA_ENV = 'ENVLIB_HILLTOP_VIA'


class SiteRefused(ValueError):  # noqa: N818 - a refusal, not a generic error
    """A site that cannot be used as configured (unknown unit, wrong datasource, ambiguous name)."""


class FetchError(RuntimeError):
    """A GetData request that failed with a server error other than 'no data in this window'."""


class ViaUnreachable(RuntimeError):  # noqa: N818 - names the route, as SiteRefused names a refusal
    """A Hilltop request that failed through the route ``ENVLIB_HILLTOP_VIA`` names. hilltop-py reports every failure
    as one ``ConnectionError``, so the route cannot tell an exit outage from the council's: the message says whether
    the exit itself still answers a connection (review nz-exit-code-1, finding A). Its own type, so the alarm names the
    route (review nz-exit-plan-1, finding A)."""


# how long the failure message waits for the exit to accept a connection
EXIT_PROBE_SECONDS = 3


def _exit_answers(host, port) -> str | None:
    """None if the exit accepts a TCP connection at ``host:port``, else why not (for ``ViaUnreachable``'s text)."""
    try:
        socket.create_connection((host, port), timeout=EXIT_PROBE_SECONDS).close()
    except OSError as e:
        return f'{type(e).__name__}: {e}'
    return None


def _via_checked(raw) -> tuple[str | None, str | None]:
    """``(normalised, None)`` for a good route, ``(None, problem)`` for a bad one. The value stays in this frame:
    ``hilltop_via`` raises from its own, which holds only the problem (Sentry sends a raising frame's locals; review
    nz-exit-code-1, finding B)."""
    if not raw or any(c.isspace() for c in raw):
        return None, 'it is empty or holds whitespace'
    try:
        u = urllib.parse.urlsplit(raw)
        port = u.port
    except ValueError:
        return None, 'it does not parse'
    if u.scheme not in ('http', 'https') or not u.hostname or not port:
        return None, 'the scheme, host or port is missing (or the port is 0)'
    if '[' in u.netloc or ':' in u.hostname:
        return None, 'an IPv6 address is not supported: use a name or an IPv4 address'
    if u.username is not None or u.password is not None or u.path not in ('', '/') or u.query or u.fragment:
        return None, 'with nothing else (no credentials, path, query or fragment)'
    return f'{u.scheme}://{u.hostname}:{port}', None


def hilltop_via(environ=None) -> str | None:
    """The route ``ENVLIB_HILLTOP_VIA`` names, normalised to ``scheme://host:port``, or None when it is unset.

    Refuses an empty value, whitespace, a scheme other than http or https, a missing host, a missing or zero port, an
    IPv6 address, credentials, and a path, query or fragment. Neither the message nor the raising frame holds the
    value."""
    if VIA_ENV not in (os.environ if environ is None else environ):
        return None
    via, problem = _via_checked((os.environ if environ is None else environ)[VIA_ENV])
    if problem is not None:
        msg = f'{VIA_ENV} must be http(s)://host:port: {problem}'
        raise ValueError(msg)
    return via


def _offset(utc_offset: str) -> np.timedelta64:
    sign = -1 if utc_offset.startswith('-') else 1
    hh, mm = utc_offset.lstrip('+-').split(':')
    return np.timedelta64(sign * (int(hh) * 60 + int(mm)), 'm')


def site_clocks(table, utc_offset='+12:00') -> dict:
    """``config.SITE_CLOCKS`` checked (0.14.0): ``{SiteID: [(server_stamp, clock), ...]}`` -> ``{SiteID:
    [(datetime64[us] server stamp, clock), ...]}``.

    A site's logger keeps its own clock, which is not always the server's (WCRC: five loggers on NZ local time while
    the server is NZST). Each entry says which clock the site's stamps are on from that server stamp: a fixed offset
    (``'+13:00'``, within 3 h of the source's), a zone in ``CLOCK_ZONES`` (local time, daylight saving included), or
    None (readings dropped: an unknown clock). Before its first entry a site keeps the source's offset, and an unlisted
    site is read as before 0.14.0. The table is per site: it covers every series the site serves."""
    if not table:
        return {}
    if not isinstance(table, dict):
        msg = f'SITE_CLOCKS must be a dict of SiteID -> [(server stamp, clock), ...], not {type(table).__name__}'
        raise TypeError(msg)
    src = _offset(utc_offset)
    out = {}
    for sid, entries in table.items():
        if isinstance(entries, (str, tuple)) or not entries:
            msg = f'SITE_CLOCKS[{sid!r}] must be a non-empty list of (server stamp, clock) pairs'
            raise ValueError(msg)
        clean = []
        for e in entries:
            stamp, clock = e
            ts = None if _missing(stamp) else pd.Timestamp(stamp)
            if ts is None or pd.isna(ts) or ts.tz is not None:  # each would apply never, or 12 h off, silently
                msg = f'SITE_CLOCKS[{sid!r}]: stamp {stamp!r} must be a server stamp without a zone (server time)'
                raise ValueError(msg)
            t = np.datetime64(ts.to_datetime64(), 'us')
            if clean and t <= clean[-1][0]:
                msg = f'SITE_CLOCKS[{sid!r}]: the stamps must increase ({stamp!r} after {clean[-1][0]!s})'
                raise ValueError(msg)
            if clock is not None and clock not in CLOCK_ZONES:
                if not (isinstance(clock, str) and CLOCK_OFFSET.fullmatch(clock)):
                    msg = (f'SITE_CLOCKS[{sid!r}]: clock {clock!r} is neither a ±HH:MM offset, a zone in {CLOCK_ZONES} '
                           'nor None')  # fmt: skip
                    raise ValueError(msg)
                if abs(_offset(clock) - src) > np.timedelta64(3, 'h'):
                    msg = f"SITE_CLOCKS[{sid!r}]: clock {clock!r} is more than 3 h from the server's {utc_offset!r}"
                    raise ValueError(msg)
            clean.append((t, clock))
        out[str(sid)] = clean
    return out


def _clock_offsets(clock) -> list:
    """The UTC offsets a clock can take (a zone: each it uses in a year)."""
    if clock in CLOCK_ZONES:
        return [np.timedelta64(int(o), 'm') for o in CLOCK_ZONE_OFFSETS[clock]]
    return [_offset(clock)]


def clock_span(entries, utc_offset) -> tuple:
    """``(lo, hi)``: how far a site's nominal UTC (server stamp minus the source offset) can sit from its true UTC,
    over all its entries (0 for the source's own clock). A request for true UTC ``[a, b]`` asks for nominal
    ``[a + lo, b + hi]``."""
    src = _offset(utc_offset)
    ds = [np.timedelta64(0, 'm')] + [o - src for _t, c in entries if c is not None for o in _clock_offsets(c)]
    return min(ds), max(ds)


def site_times(entries, utc_offset, t) -> np.ndarray:
    """The true UTC of a site's readings from their nominal UTC ``t`` (server stamp minus the source offset, as the
    fetch and the cache hold them), by the site's ``site_clocks`` entries: NaT where a reading is dropped (a None
    entry; a zone's repeated or skipped hour). The one conversion every reader uses (0.14.0)."""
    t = np.asarray(t).astype(_US)
    if not entries or t.size == 0:
        return t.copy()
    server = t + _offset(utc_offset)
    out = t.copy()
    starts = [s for s, _c in entries] + [np.datetime64('9999-01-01', 'us')]
    for (s, clock), nxt in zip(entries, starts[1:], strict=True):
        m = (server >= s) & (server < nxt)
        if not m.any():
            continue
        if clock is None:
            out[m] = np.datetime64('NaT', 'us')
        elif clock in CLOCK_ZONES:
            local = pd.DatetimeIndex(server[m]).tz_localize(clock, ambiguous='NaT', nonexistent='NaT')
            out[m] = local.tz_convert('UTC').tz_localize(None).to_numpy().astype(_US)
        else:
            out[m] = server[m] - _offset(clock)
    return out


def _missing(v) -> bool:
    return v is None or (isinstance(v, float) and np.isnan(v)) or (isinstance(v, str) and not v.strip())


def _text(v):
    return None if _missing(v) else str(v)


def parse_altitude(v) -> float | None:
    """A SiteList Altitude as metres: ``'15.62'`` and ``'7m'`` parse, anything else is None."""
    if _missing(v):
        return None
    s = str(v).strip()
    if s.endswith('m'):
        s = s[:-1].strip()
    try:
        return float(s)
    except ValueError:
        logger.warning('altitude %r is not a number of metres; treated as missing', v)
        return None


def reachable_start(now=None) -> np.datetime64:
    """The earliest instant a 100-year-limited server serves: today - 100 years + 1 day (UTC)."""
    today = (np.datetime64('now', 's') if now is None else np.datetime64(now, 's')).astype(object).date()
    try:
        back = today.replace(year=today.year - REACHABLE_YEARS)
    except ValueError:  # 29 February
        back = today.replace(year=today.year - REACHABLE_YEARS, day=28)
    return np.datetime64(back + datetime.timedelta(days=1)).astype(_US)


def server_key(base_url, hts) -> str:
    """The cache key for one server and hts file: host, path and hts file, so two councils that both
    serve ``data.hts`` never share a cache (``HilltopSource.server``; ``hilltop_assess --server``)."""
    u = urllib.parse.urlsplit(base_url)
    return f'{u.netloc}{u.path}'.strip('/').replace('/', '_') + f'_{hts}'


class HilltopSource:
    """One Hilltop server and hts file. Constructing it makes one SiteList request (hilltop-py
    checks the server answers).

    **The council source protocol** (0.15.0; ``sos.SosSource`` is the other implementation). What ``HilltopAdapter`` and
    ``hilltop_council``'s cache, assess, stations and overlap use of a source:

    - ``server`` (the cache key), ``utc_offset`` and ``_offset`` (server stamp minus true UTC),
      ``max_consecutive_failures``;
    - ``site_rows(name) -> (rows, no_coordinates, problems)``: rows keyed by SiteID with ``SiteName`` (the request key),
      ``lat``, ``lon`` and the ``SITE_PARAMETERS`` fields;
    - ``measurement_list(site_name)`` and ``measurement(site_name, name, *, variable, statistic, ml=None)``: a row with
      ``MeasurementName``, ``From``, ``To`` (None: the source has no reliable end, so windows end at now +
      ``REQUEST_AHEAD``) and ``Units`` (None with ``UNITS_PER_RESPONSE``: ``cache_jobs`` adds the configured ``units``,
      ``variable`` and ``factor``, and every answer is checked against them);
    - ``fetch(site_name, row, start, end)`` and ``_pieces(site_name, row, start, end, *, now=None)``: readings in true
      UTC, already multiplied by ``row['factor']``, as ``(t, v, q, n_conflicts)`` / ``(a, b, t, v, q, n_conflicts)``;
    - a constructor taking ``hooks={'response': fn}`` (requests-style; ``hilltop_council.Traffic`` counts with it).

    ``tests/test_source_contract.py`` runs one contract over both."""

    def __init__(
        self, base_url, hts, *, utc_offset='+12:00', timeout=120, max_consecutive_failures=3, **requests_kwargs
    ):
        self.base_url = base_url
        self.hts = hts
        self.server = server_key(base_url, hts)
        self.utc_offset = utc_offset
        self._offset = _offset(utc_offset)
        self.max_consecutive_failures = max_consecutive_failures
        self.timeout = timeout
        self.via = hilltop_via()  # the deployment's route for every Hilltop request (VIA_ENV), or None: direct
        if self.via is not None:
            if 'proxies' in requests_kwargs:
                msg = f'{VIA_ENV} is set and proxies= was given too: name the route once'
                raise ValueError(msg)
            requests_kwargs = {**requests_kwargs, 'proxies': {'http': self.via, 'https': self.via}}
            logger.info('Hilltop requests go through %s (%s)', self.via, VIA_ENV)
        self.requests_kwargs = requests_kwargs  # for direct web_service calls (the survey's MeasurementList)
        self.ht = self._call(Hilltop, base_url, hts, timeout=timeout, **requests_kwargs)  # hilltop-py lists the sites

    def _call(self, fn, *args, **kwargs):
        """One hilltop-py call. Through a route (``via``), a request that failed after hilltop-py's retries raises
        ``ViaUnreachable``, which names the route and says whether the exit itself still answers: hilltop-py reports
        every failure alike, so that is the one way to tell an exit outage from the council's."""
        try:
            return fn(*args, **kwargs)
        except requests.exceptions.RequestException as e:
            if self.via is None:
                raise
            u = urllib.parse.urlsplit(self.via)
            why = _exit_answers(u.hostname, u.port)
            side = ('the exit answers, so the council server (or the exit tunnel) failed' if why is None
                    else f'the exit does not answer ({why})')  # fmt: skip
            msg = (f'a Hilltop request to {self.base_url} failed through {VIA_ENV} {self.via}: {side}: '
                   f'{type(e).__name__}: {e}')  # fmt: skip
            raise ViaUnreachable(msg) from e

    # --- discovery -----------------------------------------------------------------------------

    def sites(self, measurement) -> tuple[dict, list]:
        """The sites serving ``measurement``, keyed by SiteID (text), from one SiteList request.

        Each row holds ``SiteName``, ``lat``/``lon`` (floats) and the raw text of every
        ``SITE_PARAMETERS`` field (None when missing). Returns ``(rows, no_coordinates)``: sites
        without coordinates are left out and named. Raises on a missing or duplicate SiteID.
        """
        rows, no_coords, problems = self.site_rows(measurement)
        if problems:
            raise ValueError(problems[0]['message'])
        return rows, no_coords

    def site_rows(self, measurement) -> tuple[dict, list, list]:
        """``sites`` without raising: returns ``(rows, no_coordinates, problems)``, where ``problems`` lists
        ``{'message', 'site_id', 'rows'}`` for each missing SiteID (``site_id`` None, one row) and each SiteID
        shared by several sites (all of them, none kept in ``rows``). The caller decides whether a problem
        matters (``HilltopAdapter`` fails only when a usable site is involved)."""
        df = self._call(self.ht.get_site_list, location='LatLong', measurement=measurement,
                        site_parameters=list(SITE_PARAMETERS), convert=False)  # fmt: skip
        by_id, no_coords, problems = {}, [], []
        for rec in df.to_dict('records'):
            name = rec['SiteName']
            sid = _text(rec.get('SiteID'))
            lat, lon = _text(rec.get('Latitude')), _text(rec.get('Longitude'))
            if lat is None or lon is None:
                # coordinates first: a site without them is never published, so a missing SiteID there is not a
                # problem (MDC's 231 such entries were logged as SiteID warnings on every run; 0.12.1)
                no_coords.append(name)
                continue
            row = {'SiteName': name, 'lat': float(lat), 'lon': float(lon)}
            row |= {k: _text(rec.get(k)) for k in SITE_PARAMETERS}
            if sid is None:
                problems.append({'message': f'site {name!r} has no SiteID: station_ref needs one at every site',
                                 'site_id': None, 'rows': [row]})  # fmt: skip
                continue
            by_id.setdefault(sid, []).append(row)
        rows = {}
        for sid, rs in by_id.items():
            if len(rs) > 1:
                names = ' and '.join(repr(r['SiteName']) for r in rs)
                problems.append({'message': f'SiteID {sid!r} is shared by {names}', 'site_id': sid, 'rows': rs})
                continue
            rows[sid] = rs[0]
        if no_coords:
            logger.info('%s: %d site(s) without coordinates left out: %s', measurement, len(no_coords), no_coords)
        return rows, no_coords, problems

    def measurement_list(self, site_name):
        """A site's MeasurementList (a DataFrame). Raises ``FetchError`` on an empty one: a site the SiteList lists
        under a measurement never has an empty list, so the server failed the request (GWRC answered whole bursts
        this way, 2026-12-09); it is an error for the streak rule, not a refusal."""
        ml = self._call(self.ht.get_measurement_list, site_name)
        if ml.empty:
            msg = f'{site_name!r}: empty MeasurementList (a failed request)'
            raise FetchError(msg)
        return ml

    def measurement(self, site_name, name, *, variable, statistic, ml=None) -> dict:
        """The MeasurementList row for ``name`` at ``site_name``, checked, plus ``factor`` (the
        unit conversion to the envlib unit). Raises ``SiteRefused`` when the row is missing,
        ambiguous, from the wrong kind of datasource, or in an unknown unit. ``ml``: the site's
        MeasurementList when the caller has it already (``measurement_list``)."""
        if ml is None:
            ml = self.measurement_list(site_name)
        sel = ml[ml['MeasurementName'].str.lower() == name.lower()] if 'MeasurementName' in ml else ml.iloc[0:0]
        if sel.empty:
            msg = f'{site_name!r}: no measurement {name!r}'
            raise SiteRefused(msg)
        if len(sel) > 1:
            msg = f'{site_name!r}: measurement {name!r} is ambiguous ({len(sel)} rows); name it by its RequestAs'
            raise SiteRefused(msg)
        row = {k: v for k, v in sel.iloc[0].to_dict().items() if not (isinstance(v, float) and np.isnan(v))}
        types = DATA_TYPES.get(variable, DEFAULT_DATA_TYPES)
        if row.get('DataType') not in types or row.get('TSType') not in STANDARD_TSTYPES:
            msg = f'{site_name!r}: {name!r} is {row.get("DataType")}/{row.get("TSType")}, not a standard time series'
            raise SiteRefused(msg)
        want = INTERPOLATION[statistic]
        if row.get('Interpolation') != want:
            msg = (
                f'{site_name!r}: {name!r} has Interpolation {row.get("Interpolation")!r}; {statistic!r} needs {want!r}'
            )
            raise SiteRefused(msg)
        units = row.get('Units')
        factor = UNITS[variable].get(units)
        if factor is None:
            known = sorted(UNITS[variable])
            msg = f'{site_name!r}: {name!r} is in unknown units {units!r} for {variable} (known: {known})'
            raise SiteRefused(msg)
        row['factor'] = factor
        return row

    # --- fetch ---------------------------------------------------------------------------------

    def _local(self, t_utc) -> str:
        return str((np.datetime64(t_utc, 's') + self._offset).astype('datetime64[s]'))

    def fetch_piece(self, site_name, row, start, end, *, include_end=True) -> tuple:
        """One GetData request over ``[start, end]`` (UTC). Returns ``(times, values, quality,
        n_conflicts)``: UTC ``datetime64[us]`` stamps, converted values, quality codes (NaN where
        the server sends none) and the number of stamps dropped because the server sent two
        different values for them. ``include_end=False`` drops a stamp at ``end`` (the next piece
        starts there)."""
        try:
            df = self._call(self.ht.get_data, site_name, row['MeasurementName'], from_date=self._local(start),
                            to_date=self._local(end), quality_codes=True, raise_errors=True)  # fmt: skip
        except ValueError as e:
            if NO_DATA.fullmatch(str(e).strip()):
                return _empty_piece()
            msg = f'{site_name!r} {row["MeasurementName"]!r} {start}..{end}: {e}'
            raise FetchError(msg) from e
        if df.empty or 'Value' not in df:
            return _empty_piece()
        t = df['Time'].to_numpy().astype(_US) - self._offset
        v = pd.to_numeric(df['Value'], errors='coerce').to_numpy(dtype='float64') * float(row['factor'])
        q = (pd.to_numeric(df['QualityCode'], errors='coerce').to_numpy(dtype='float64') if 'QualityCode' in df
             else np.full(t.size, np.nan))  # fmt: skip
        keep = np.isfinite(v)
        if not include_end:
            keep &= t < np.datetime64(end, 'us')
        return _dedupe(t[keep], v[keep], q[keep])

    def fetch(self, site_name, row, start, end) -> tuple:
        """All readings in ``[start, end]`` (UTC), in adaptive pieces, clipped to the reachable
        start. Returns ``(times, values, quality, n_conflicts)``."""
        parts = list(self._pieces(site_name, row, start, end))
        if not parts:
            return _empty_piece()
        t = np.concatenate([p[2] for p in parts])
        v = np.concatenate([p[3] for p in parts])
        q = np.concatenate([p[4] for p in parts])
        return t, v, q, sum(p[5] for p in parts)

    def _pieces(self, site_name, row, start, end, *, now=None):
        """Yield ``(a, b, t, v, q, n_conflicts)`` per piece over ``[start, end]``, oldest first."""
        # whole seconds: the request is sent in whole seconds, so a sub-second bound would serve a
        # piece's end stamp twice
        a = max(np.datetime64(start, 's'), reachable_start(now)).astype('datetime64[us]')
        end = np.datetime64(end, 's').astype('datetime64[us]')
        days = PIECE_START_DAYS
        while a <= end:
            b = min(a + np.timedelta64(days, 'D'), end)
            last = b == end
            t, v, q, nc = self.fetch_piece(site_name, row, a, b, include_end=last)
            yield a, b, t, v, q, nc
            if t.size < PIECE_GROW_BELOW:
                days = min(days * 2, PIECE_MAX_DAYS)
            elif t.size > PIECE_SHRINK_ABOVE:
                days = max(days // 2, PIECE_MIN_DAYS)
            if last:
                break
            a = b

    def fetch_many(self, jobs, start, end):
        """Fetch ``jobs`` (iterable of ``(site_name, row)``) over one window. Yields ``(job,
        result, error)``: a failed site is reported, not raised, until
        ``max_consecutive_failures`` sites fail in a row, which raises (a dead server costs
        hilltop-py's retries, over a minute, per request)."""
        failures = 0
        for job in jobs:
            try:
                res = self.fetch(job[0], job[1], start, end)
            except Exception as e:  # reported per site, counted below
                failures += 1
                logger.warning('fetch failed for %r: %s', job[0], e)
                if failures >= self.max_consecutive_failures:
                    msg = f'{failures} sites failed in a row; last: {job[0]!r}: {e}'
                    raise FetchError(msg) from e
                yield job, None, e
                continue
            failures = 0
            yield job, res, None


def _empty_piece():
    return np.empty(0, _US), np.empty(0, 'float64'), np.empty(0, 'float64'), 0


def _dedupe(t, v, q):
    """Sort; collapse exact duplicate readings; drop every copy of a stamp served with two
    different values (and count them), so a point product never sees a duplicate."""
    order = np.argsort(t, kind='stable')
    t, v, q = t[order], v[order], q[order]
    if t.size < 2:  # noqa: PLR2004
        return t, v, q, 0
    same_t = np.concatenate([[False], t[1:] == t[:-1]])
    if not same_t.any():
        return t, v, q, 0
    exact = same_t & np.concatenate([[False], v[1:] == v[:-1]])
    t, v, q = t[~exact], v[~exact], q[~exact]
    dup = np.concatenate([[False], t[1:] == t[:-1]])
    bad = dup | np.concatenate([dup[1:], [False]])
    n_conflicts = int(np.unique(t[bad]).size)
    if n_conflicts:
        logger.warning('%d stamp(s) served with conflicting values dropped (first %s)', n_conflicts, t[bad][0])
    return t[~bad], v[~bad], q[~bad], n_conflicts


def stations(rows: dict) -> dict:
    """The toolkit stations dict from ``HilltopSource.sites`` rows: keyed by SiteID, with
    ``lon``, ``lat``, ``name`` (SiteName), ``altitude`` (metres or None), ``alt_name``
    (FirstSynonym) and ``lawa_id`` (LawaSiteID)."""
    return {
        sid: {
            'lon': r['lon'],
            'lat': r['lat'],
            'name': r['SiteName'],
            'altitude': parse_altitude(r.get('Altitude')),
            'alt_name': r.get('FirstSynonym'),
            'lawa_id': r.get('LawaSiteID'),
        }
        for sid, r in rows.items()
    }


# --- the record cache ---------------------------------------------------------------------------


def _slug(name: str) -> str:
    return urllib.parse.quote(str(name), safe='')


def _json_safe(row: dict) -> dict:
    out = {}
    for k, v in row.items():
        if isinstance(v, (pd.Timestamp, datetime.datetime, np.datetime64)):
            out[k] = str(pd.Timestamp(v).isoformat())
        elif isinstance(v, np.generic):
            out[k] = v.item()
        else:
            out[k] = v
    return out


def _atomic_write(path: pathlib.Path, write) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as f:
            write(f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def site_dir(cache_dir, server, measurement, site_id) -> pathlib.Path:
    """A site's cache directory; ``server`` is ``HilltopSource.server`` (host, path and hts file).
    The measurement name is matched regardless of case (Hilltop's own matching is case-insensitive)."""
    return pathlib.Path(cache_dir).expanduser() / _slug(server) / _slug(measurement.lower()) / _slug(site_id)


def save_sites(rows: dict, cache_dir, server, measurement, *, now=None) -> pathlib.Path:
    """Save one SiteList result (the rows from ``HilltopSource.sites``) beside the cache."""
    stamp = str(np.datetime64('now', 's') if now is None else np.datetime64(now, 's')).replace(':', '')
    path = pathlib.Path(cache_dir).expanduser() / _slug(server) / _slug(measurement.lower()) / f'sites-{stamp}.json'
    _atomic_write(path, lambda f: f.write(json.dumps(rows, indent=1, ensure_ascii=False).encode('utf-8')))
    return path


def _read_manifest(d: pathlib.Path):
    p = d / 'manifest.json'
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


def cache_record(source: HilltopSource, site_id, site_row: dict, measurement_row: dict, cache_dir, *,
                 start=None, end=None, now=None) -> dict:  # fmt: skip
    """Fetch a site's record into the cache, resuming: the leading contiguous run of pieces
    fetched at least ``FINAL_AFTER`` after their end is kept (and every piece older than the
    100-year limit, which the server no longer serves), and fetching restarts after it.

    The window defaults to the measurement's ``From``/``To``, clipped to the reachable start.
    Each piece is one ``.npz`` (``t`` int64 us UTC, ``v``, ``q``) under a name no manifest uses,
    written atomically; the manifest is written once a span is complete, so a failed call leaves
    the previous record in place. Returns the manifest.

    Use one ``start`` per site and one process at a time. A call with a later ``start`` or an earlier
    ``end`` than the cache holds drops the non-final (recent) pieces outside its window; they are
    fetched again by the next full call. Two processes caching one site at once can overwrite each
    other's manifest.
    """
    now = np.datetime64('now', 'us') if now is None else np.datetime64(now, 'us')
    mname = measurement_row['MeasurementName']
    d = site_dir(cache_dir, source.server, mname, site_id)
    # the MeasurementList's From/To are the server's local time
    if start is None:
        start = pd.Timestamp(measurement_row['From']).to_datetime64().astype(_US) - source._offset
    if end is None and measurement_row.get('To') is None:  # an SOS listing's end is a snapshot: never used (0.15.0)
        end = now + REQUEST_AHEAD
    elif end is None:  # a site whose logger runs ahead of the server's offset stamps past now (0.14.0)
        end = min(pd.Timestamp(measurement_row['To']).to_datetime64().astype(_US) - source._offset,
                  now + REQUEST_AHEAD)  # fmt: skip
    start = max(np.datetime64(start, 'us'), reachable_start(now))
    end = np.datetime64(end, 'us')
    old = _read_manifest(d) or {}
    old_pieces = old.get('pieces', [])
    named = {p['file'] for p in old_pieces}
    # (A crashed call can leave piece files the manifest never names. They are left alone: they are
    # harmless, read_record reads only named pieces, and sweeping them is unsafe when another
    # process is caching the same site.)
    reach = reachable_start(now)
    # kept: the leading run of FINAL pieces that is contiguous (each starts where the last ended).
    # Anything after a non-final piece or a hole is refetched. A piece the server no longer serves
    # (older than the 100-year limit) is always kept: the cache holds its only copy.
    kept = []
    for p in old_pieces:
        final = np.datetime64(p['fetched_at'], 'us') >= np.datetime64(p['end'], 'us') + FINAL_AFTER
        unreachable = np.datetime64(p['end'], 'us') <= reach
        if not unreachable and (not final or (kept and p['start'] != kept[-1]['end'])):
            break
        kept.append(p)
    stale = old_pieces[len(kept) :]
    manifest = {
        'site_id': str(site_id),
        'site_name': site_row['SiteName'],
        'measurement': _json_safe(measurement_row),
        'utc_offset': source.utc_offset,
        'reachable_start': str(reachable_start(now)),
        'pieces': list(old_pieces),
    }

    def fetch(fa, fb):
        out = []
        for pa, pb, t, v, q, nc in source._pieces(site_row['SiteName'], measurement_row, fa, fb, now=now):
            base = f'{str(pa)[:19].replace(":", "")}_{str(pb)[:19].replace(":", "")}'
            fname, k = f'{base}.npz', 1
            while fname in named or (d / fname).exists():  # never overwrite a file a manifest may name
                fname, k = f'{base}_{k}.npz', k + 1
            named.add(fname)
            _atomic_write(d / fname, lambda f, t=t, v=v, q=q: np.savez(f, t=t.astype('int64'), v=v, q=q))
            out.append({'start': str(pa), 'end': str(pb), 'file': fname, 'n': int(t.size), 'n_conflicts': int(nc),
                        'fetched_at': str(now)})  # fmt: skip
        return out

    # Each fetch writes its piece files first and the manifest only once the span is complete, so a
    # failure part-way leaves the previous manifest (and the data it names) in place, and the next
    # call fetches the span again. A hole between pieces can therefore never be recorded.
    prefix = []
    if kept and start < np.datetime64(kept[0]['start'], 'us'):
        # an earlier call started later: fetch the opening span, so the record is contiguous from start
        prefix = fetch(start, np.datetime64(kept[0]['start'], 'us'))
        manifest['pieces'] = prefix + old_pieces
        _write_manifest(d, manifest)
    a = np.datetime64(kept[-1]['end'], 'us') if kept else start
    if a < end:
        fresh = fetch(a, end)
        manifest['pieces'] = prefix + kept + fresh
        _write_manifest(d, manifest)
        # the replaced pieces go only after the manifest stops naming them
        keep_files = {p['file'] for p in manifest['pieces']}
        for p in stale:
            if p['file'] not in keep_files:
                (d / p['file']).unlink(missing_ok=True)
    else:
        manifest['pieces'] = prefix + kept + stale
        _write_manifest(d, manifest)
    return manifest


def _write_manifest(d: pathlib.Path, manifest: dict) -> None:
    data = json.dumps(manifest, indent=1, ensure_ascii=False).encode('utf-8')
    _atomic_write(d / 'manifest.json', lambda f: f.write(data))


def read_record(cache_dir, server, measurement, site_id) -> tuple:
    """A cached record as ``(times, values, quality)``: UTC ``datetime64[us]`` stamps in time
    order, with any reading repeated across piece edges collapsed."""
    d = site_dir(cache_dir, server, measurement, site_id)
    manifest = _read_manifest(d)
    if manifest is None or not manifest['pieces']:
        return np.empty(0, _US), np.empty(0, 'float64'), np.empty(0, 'float64')
    ts, vs, qs = [], [], []
    for p in manifest['pieces']:
        with np.load(d / p['file']) as z:
            ts.append(z['t'])
            vs.append(z['v'])
            qs.append(z['q'])
    t, v, q, _nc = _dedupe(np.concatenate(ts).astype(_US), np.concatenate(vs), np.concatenate(qs))
    return t, v, q


def cached_ahead(cache_dir, server, measurement, site_id, entries, utc_offset, *, ignore_zeros=False):
    """``(true stamp, fetched_at)`` of a cached reading whose true UTC (through ``entries``) was more than
    ``FUTURE_TOLERANCE`` after the moment its piece was fetched, or None (0.14.0; review wcrc-clocks-code-1, finding 3).
    Such a reading came from a logger running ahead of its table, so a backfill from this record would store its
    values late. ``ignore_zeros`` skips zeros (a site named in ``early_heartbeats``)."""
    d = site_dir(cache_dir, server, measurement, site_id)
    manifest = _read_manifest(d)
    for p in (manifest or {}).get('pieces', []):
        with np.load(d / p['file']) as z:
            t, v = z['t'].astype(_US), z['v']
        tt = site_times(entries, utc_offset, t)
        fetched = np.datetime64(p['fetched_at'], 'us')
        bad = ~np.isnat(tt) & (tt > fetched + FUTURE_TOLERANCE)
        if ignore_zeros:
            bad &= v != 0
        if bad.any():
            return tt[bad].max(), fetched
    return None


# --- the runner's adapter ---------------------------------------------------------------------------------


class HilltopAdapter:
    """``runner.Adapter`` for one Hilltop server.

    ``series``: a council config's ``SERIES`` (``{key: {'measurement', 'variable', 'statistic', 'units'}}``).
    ``usable(site_id, site_list_row)`` decides which sites are published (default: a ``DataLicense`` of
    ``'CC BY 4.0'``). ``cache_dir``: the raw cache ``record`` reads (for ``backfill``).

    Each run makes one SiteList request per series (SiteID to SiteName, which councils rename). A missing or
    shared SiteID at a site the ``usable`` rule rejects is skipped and logged; at a usable site it raises.
    Updates fetch with the configured measurement name and unit; the units table gives the conversion.
    ``check`` (the daily measurement check) asks each site's MeasurementList: a site whose row no longer
    matches config (another unit, another datasource kind) is refused for that run only and reported, and
    the next run fetches it again. Verifying the unit on every fetch is backlog (OPEN_WORK "Verify each
    fetch's unit").

    **A series that names several measurements** (``series_names``, 0.13.0) reads one SiteList per name, and each
    site is fetched under the name recorded for it in ``measurements`` (``{series_key: {SiteID: {'name', 'listed'}}}``,
    ``stations.py``'s ``MEASUREMENTS``, written by ``hilltop_council stations`` from ``resolve``). A run never chooses:
    a SiteList with no rows for a configured name is a failed request (``FetchError``), and a usable site the record
    does not hold, whose recorded name no longer lists it, or whose listing names differ from the record, is reported
    in ``drain_alarms`` (the runner alarms) and left as recorded. The daily check also reports a recorded name that has
    stopped while another listed name runs (``STALE_CHOICE_DAYS``). A series with one name works as before 0.13.0.
    """

    # what a reading stamped ahead of real time contradicts, named in the clock alarms (sos.SosAdapter: its UTC)
    CLOCK_REFERENCE = 'config.SITE_CLOCKS'

    def __init__(self, source: HilltopSource, series: dict, *, usable=None, cache_dir=None, measurements=None,
                 clocks=None, early_heartbeats=()):  # fmt: skip
        self.source = source
        self.series = series
        self.clocks = site_clocks(clocks, source.utc_offset)  # refuses a malformed table at construction
        # sites whose event series send zero heartbeats stamped ahead (WCRC's Ahaura): their future zeros are only
        # dropped, and the check does not alarm on them (review wcrc-clocks-code-1, finding 4: named, not every gauge)
        if isinstance(early_heartbeats, str):
            msg = 'early_heartbeats must be a list of SiteIDs, not a string'
            raise TypeError(msg)
        self.early_heartbeats = {str(s) for s in early_heartbeats or ()}
        self.usable = usable or (lambda _sid, row: row.get('DataLicense') == 'CC BY 4.0')
        self.cache_dir = cache_dir
        self.recorded = measurements or {}
        self._rows = {}
        self._names = {}  # series key -> {ref: the measurement name it is fetched under}
        self._listed = {}  # series key -> {name: every site its SiteList lists, usable or not}
        self._unlisted_factors = {}
        self._unlisted_excluded = {}
        self._pin_problems = {}
        self._empty_lists = {}  # series key -> its names whose SiteList had no rows at the last discovery
        self._alarms = []  # (alarm name, ref, message), drained by the runner
        self.unchecked = {}  # series key -> refs whose last daily check failed to read the MeasurementList
        for key, s in series.items():
            if UNITS.get(s['variable'], {}).get(s['units']) is None:
                msg = f'series {key!r}: unit {s["units"]!r} is not in hilltop.UNITS for {s["variable"]!r}'
                raise ValueError(msg)
            series_names(s, key)  # refuses a malformed name list
            site_measurements(s, key)  # and a pin to a name the series does not have
            site_factors(s, key)  # refuses a bad factor at construction
            site_excluded(s, key)  # and a malformed exclusion

    def names(self, key) -> list:
        """The series' measurement names in order of preference (``series_names``, without units)."""
        return [n for n, _u in series_names(self.series[key], key)]

    def _name_alarm(self, key, ref, msg):
        """Queue a measurement-name alarm (``drain_alarms``) and log it, so a supervised path that never drains (a
        create, a backfill) still shows it."""
        logger.warning('name:%s %s: %s', key, ref, msg)
        self._alarms.append((f'name:{key}', ref, msg))

    def drain_alarms(self) -> list:
        """The name alarms since the last call, as ``(alarm name, ref, message)``; the runner raises each."""
        out, self._alarms = self._alarms, []
        return out

    def discover(self, key) -> tuple:
        """Every usable, not excluded site listed under any of the series' names: ``({SiteID: SiteList row},
        {SiteID: [names listing it, in order]})``. One SiteList per name. SiteID problems (missing, shared within one
        list, or one SiteID with another name or other coordinates in another list) raise at a usable site and are
        skipped elsewhere. With several names, a SiteList with no rows is never read as "no site serves it" (a
        misspelling, a withdrawn sensor or a server that failed; review wcrc-names-plan-1, finding 1). It is a config
        problem (``config_problems``: ``check`` and the cache command refuse, an update raises an alarm and goes on),
        and the sites recorded under that name are left out with an alarm, so none moves to another sensor (review
        wcrc-names-code-1, finding 3; Mike, 2026-12-15)."""
        names = self.names(key)
        excluded = site_excluded(self.series[key], key)
        multi = len(names) > 1
        merged, listing, problems, by_name = {}, {}, [], {}
        self._empty_lists[key] = []
        for name in names:
            rows, no_coords, probs = self.source.site_rows(name)
            if multi and not rows and not no_coords and not probs:
                self._empty_lists[key].append(name)
            by_name[name] = rows
            problems += [dict(p, measurement=name) for p in probs]
            for sid, row in rows.items():
                if sid in merged and (merged[sid]['SiteName'], merged[sid]['lat'], merged[sid]['lon']) != (
                        row['SiteName'], row['lat'], row['lon']):  # fmt: skip
                    problems.append({'message': f'SiteID {sid!r} is {merged[sid]["SiteName"]!r} in one SiteList and '
                                                f'{row["SiteName"]!r} (or elsewhere) in the {name!r} one',
                                     'site_id': sid, 'rows': [merged[sid], row], 'measurement': name})  # fmt: skip
                    continue
                merged.setdefault(sid, row)
                listing.setdefault(sid, []).append(name)
        bad = set()
        for p in problems:
            if any(self.usable(p['site_id'], r) and p['site_id'] not in excluded for r in p['rows']):
                msg = f'{p["measurement"]}: {p["message"]} (a usable site)'
                raise ValueError(msg)
            logger.warning('%s: %s; skipped (not a usable site)', p['measurement'], p['message'])
            bad.add(p['site_id'])
        self._listed[key] = by_name  # every listed site, usable or not (the cache saves them for the assessment)
        listed_any = set(merged)
        self._unlisted_factors[key] = sorted(set(site_factors(self.series[key], key)) - listed_any)
        self._unlisted_excluded[key] = sorted(excluded - listed_any)
        self._pin_problems[key] = resolve(names, site_measurements(self.series[key], key),
                                          {n: set(r) for n, r in by_name.items()})[1]  # fmt: skip
        for what, sids in (('site_factors', self._unlisted_factors[key]), ('excluded', self._unlisted_excluded[key])):
            if sids:
                # a warning, never a stop: a council withdrawing one such site must not stop every dataset (code
                # review mdc-gaps-code-1, finding 2); `check` refuses it (config_problems)
                logger.warning('%s: %s for SiteID(s) %s, which the SiteList does not list with coordinates', key,
                               what, sids)  # fmt: skip
        keep = {sid: r for sid, r in merged.items()
                if sid not in bad and self.usable(sid, r) and sid not in excluded}  # fmt: skip
        return keep, {sid: listing[sid] for sid in keep}

    def stations(self, key) -> dict:
        rows, listing = self.discover(key)
        names = self.names(key)
        if len(names) == 1:
            chosen = dict.fromkeys(rows, names[0])
        else:
            chosen = {}
            record = self.recorded.get(key, {})
            pins = site_measurements(self.series[key], key)
            for sid in rows:
                rec = record.get(sid)
                if rec is None:
                    self._name_alarm(key, sid, f'listed under {listing[sid]} but not in the recorded choice '
                                     f'(MEASUREMENTS); left out until {RUNBOOK} add it')  # fmt: skip
                    continue
                if rec['name'] not in listing[sid]:
                    self._name_alarm(key, sid, f'its recorded name {rec["name"]!r} no longer lists it (listed under '
                                     f'{listing[sid]}); left out. To move it: pin a name, then {RUNBOOK} and '
                                     '`backfill`')  # fmt: skip
                    continue
                if listing[sid] != list(rec['listed']) or pins.get(sid, rec['name']) != rec['name']:
                    pinned = '' if sid not in pins else f' (pinned to {pins[sid]!r})'
                    self._name_alarm(key, sid, f'listed under {listing[sid]}, recorded under {list(rec["listed"])} '
                                     f'with {rec["name"]!r}{pinned}: a name was added, withdrawn or pinned since the '
                                     f'record; still fetched under the recorded name until {RUNBOOK} are run '
                                     'again')  # fmt: skip
                chosen[sid] = rec['name']
        # `record`, `check`, the cache command and the backfill all read these rows, so the exclusion holds in each
        self._rows[key] = {sid: rows[sid] for sid in chosen}
        self._names[key] = chosen
        return stations(self._rows[key])

    def config_problems(self, key) -> list:
        """Config that names what the server no longer lists (``runner.check`` refuses on any): a ``site_factors``
        or ``excluded`` SiteID no SiteList of the series lists with coordinates, or a pin to a name whose SiteList does
        not list the site. Updates only warn about these."""
        if key not in self._unlisted_factors:
            self.discover(key)
        names = self.names(key)
        where = f'the {names[0]!r} SiteList does not list' if len(names) == 1 else f'no SiteList of {names} lists'
        out = [f'series {key!r}: {what} SiteID {sid!r}, which {where} with coordinates'
               for what, sids in (('site_factors for', self._unlisted_factors[key]),
                                  ('excluded', self._unlisted_excluded[key]))
               for sid in sids]  # fmt: skip
        out += [f'series {key!r}: the {n!r} SiteList has no sites (a failed request, a withdrawn sensor or a name the '
                'server does not know); the sites recorded under it are left out'
                for n in self._empty_lists.get(key, [])]  # fmt: skip
        if self.clocks and key == next(iter(self.series)):  # the table is per site: reported once, under one series
            listed = set()
            for k in self.series:
                if k not in self._listed:
                    self.discover(k)
                listed |= {sid for sids in self._listed[k].values() for sid in sids}
            out += [f'SITE_CLOCKS names SiteID {sid!r}, which no SiteList of any series lists'
                    for sid in sorted(set(self.clocks) - listed)]  # fmt: skip
        return out + [f'series {key!r}: {p}' for p in self._pin_problems.get(key, [])]

    def _name_of(self, key, ref) -> str:
        if key not in self._names:
            self.stations(key)
        return self._names[key][ref]

    def _row(self, key, ref) -> dict:
        s = self.series[key]
        name = self._name_of(key, ref)
        units = dict(series_names(s, key))[name]
        # units and variable (0.15.0): an SOS source checks each answer's unit against them
        return {'MeasurementName': name, 'factor': UNITS[s['variable']][units], 'units': units,
                'variable': s['variable']}  # fmt: skip

    def _site_name(self, key, ref) -> str:
        if key not in self._rows:
            self.stations(key)
        return self._rows[key][ref]['SiteName']

    def _true_times(self, ref, t, v, q) -> tuple:
        """Readings on the site's true UTC (``site_times``), the dropped ones removed, sorted, duplicates resolved as
        ``_dedupe`` does (an entry boundary can bring two readings to one stamp). Unchanged for an unlisted site."""
        entries = self.clocks.get(str(ref))
        if not entries:
            return t, v, q
        tt = site_times(entries, self.source.utc_offset, t)
        keep = ~np.isnat(tt)
        return _dedupe(tt[keep], v[keep], q[keep])[:3]

    def fetch(self, key, ref, start, end, *, now=None) -> tuple:
        """A site's readings over true UTC ``[start, end]``. The request covers the site's clock (``clock_span``) and
        reaches ``REQUEST_AHEAD`` past ``end``; the readings are put on true UTC, then trimmed (one order for fetch
        and ``record``). A reading more than ``FUTURE_TOLERANCE`` after ``now`` (the clock at fetch time) means the
        site's logger runs ahead of what the table says: the site is withheld for this run (an empty fetch) and
        ``clock:<key>`` raised. A future zero on an event series is an early heartbeat (WCRC's Ahaura): it is only
        dropped."""
        now = np.datetime64('now', 'us') if now is None else np.datetime64(now, 'us')
        lo, hi = clock_span(self.clocks.get(str(ref), []), self.source.utc_offset)
        start, end = np.datetime64(start, 'us'), np.datetime64(end, 'us')
        t, v, q, _nc = self.source.fetch(self._site_name(key, ref), self._row(key, ref), start + lo,
                                         end + hi + REQUEST_AHEAD)  # fmt: skip
        t, v, q = self._true_times(ref, t, v, q)
        future = t > now + FUTURE_TOLERANCE
        if future.any():
            heartbeat = future & (v == 0) if self._early_heartbeats(key, ref) else np.zeros(t.size, bool)
            if (future & ~heartbeat).any():
                self._clock_alarm(key, ref, f'{int(future.sum())} reading(s) stamped after now (the newest '
                                  f'{str(t[future][-1])[:16]} UTC at {str(now)[:16]} UTC): its logger runs ahead of '
                                  f'{self.CLOCK_REFERENCE}; withheld from this run')  # fmt: skip
                return _empty_piece()[:3]
            logger.info('%s %s: %d early heartbeat(s) dropped', key, ref, int(heartbeat.sum()))
        keep = (t >= start) & (t <= end)
        return t[keep], v[keep] * site_factor(self.series[key], key, ref), q[keep]

    def _early_heartbeats(self, key, ref) -> bool:
        """A named site's event series: its future zeros are early heartbeats, dropped without an alarm."""
        return self.series[key].get('logging') == 'events' and str(ref) in self.early_heartbeats

    def _clock_alarm(self, key, ref, msg):
        """Queue a clock alarm (``drain_alarms``) and log it, as ``_name_alarm``."""
        logger.warning('clock:%s %s: %s', key, ref, msg)
        self._alarms.append((f'clock:{key}', ref, msg))

    def _last_readings(self, ref, ml, units) -> dict:
        """``{name: true UTC of its last reading}`` from a MeasurementList's ``To`` (server time), for the series'
        names, through the site's clock (``site_times``). An empty or dropped ``To`` is no evidence either way."""
        last = {}
        for row in ml.to_dict('records'):
            n = next((u for u in units if u.lower() == str(row.get('MeasurementName', '')).lower()), None)
            to = pd.Timestamp(row['To']) if n is not None and not _missing(row.get('To')) else pd.NaT
            if not pd.isna(to):  # (review wcrc-names-code-1, finding 12)
                nominal = np.array([to.to_datetime64().astype(_US) - self.source._offset])
                true = site_times(self.clocks.get(str(ref)), self.source.utc_offset, nominal)[0]
                if not np.isnat(true):
                    last[n] = true
        return last

    def _stale_choice(self, ref, ml, name, units, now):
        """A message when ``name``'s last reading (MeasurementList ``To``, server time) is more than
        ``STALE_CHOICE_DAYS`` old while another of the series' names on the list is within it, else None."""
        last = self._last_readings(ref, ml, units)
        cutoff = now - np.timedelta64(STALE_CHOICE_DAYS, 'D')
        if name not in last or last[name] >= cutoff:
            return None
        live = [n for n in units if n != name and n in last and last[n] >= cutoff]
        if not live:
            return None
        return (f'its recorded name {name!r} has no reading since {str(last[name])[:16]} UTC while {live} run: pin '
                f'one, then {RUNBOOK} and `backfill`')

    def check(self, key, refs, now=None) -> dict:
        """The daily measurement check: ``{ref: reason}`` for each site whose MeasurementList no longer matches config
        (a refusal: the runner alarms and leaves the site out of this run).

        A site whose MeasurementList request fails (an empty list counts as one, a `FetchError`: hilltop-py's `Hilltop`
        class returns it when the server answers with an error) is NOT refused: a failed request says nothing about the
        site, so it stays in the run, unchecked, and is named in ``self.unchecked[key]`` and one warning (0.12.2;
        reviews gwrc-plan-1 finding 5 and gwrc-gate-code-1 finding 9). ``source.max_consecutive_failures`` failures in
        a row, or failures at more than half the sites, raise: the server is failing, and the runner skips the check for
        this run.

        With several names (0.13.0), a site whose recorded name is missing from its MeasurementList, or has no reading
        for ``STALE_CHOICE_DAYS`` while another of the series' names it serves has, is also reported in
        ``drain_alarms`` (the remedy: pin the other name, ``cache --sites``, ``stations``, ``backfill``); a missing
        name is refused as before, a stopped one stays in the run."""
        s = self.series[key]
        units = dict(series_names(s, key))
        multi = len(units) > 1
        now = np.datetime64('now', 'us') if now is None else np.datetime64(now, 'us')
        refused, unchecked, streak = {}, [], 0
        for ref in refs:
            site_name = self._site_name(key, ref)  # outside the catch: a lookup error is a bug, not the server's
            name = self._name_of(key, ref)
            try:
                ml = self.source.measurement_list(site_name)
                m = self.source.measurement(site_name, name, variable=s['variable'], statistic=s['statistic'], ml=ml)
            except SiteRefused as e:
                refused[ref], streak = str(e), 0
                if multi:
                    self._name_alarm(key, ref, f'its recorded name {name!r} is refused: {e}. To move it: pin a name, '
                                     f'then {RUNBOOK} and `backfill`')  # fmt: skip
                continue
            except Exception:  # a failed request: the site stays unchecked, unless the server is failing
                streak += 1
                unchecked.append(ref)
                if streak >= self.source.max_consecutive_failures or len(unchecked) > len(refs) // 2:
                    raise
                continue
            streak = 0
            to = self._last_readings(ref, ml, units).get(name)
            if self._early_heartbeats(key, ref):  # `To` may be an early heartbeat, which the check cannot tell apart
                pass
            elif to is not None and now + FUTURE_TOLERANCE < to <= now + MAX_CLOCK_LEAD:  # a logger running ahead
                self._clock_alarm(key, ref, f'its last reading is stamped {str(to)[:16]} UTC at {str(now)[:16]} UTC: '
                                  f'its logger runs ahead of {self.CLOCK_REFERENCE}')  # fmt: skip
            elif to is not None and to > now + MAX_CLOCK_LEAD:
                logger.info('%s %s: a stray reading stamped %s UTC (not a clock; never fetched)', key, ref,
                            str(to)[:16])  # fmt: skip
            if not unit_matches(m, s['variable'], units[name]):
                refused[ref] = f'units {m.get("Units")!r}, config expects {units[name]!r}'
            elif multi:
                stale = self._stale_choice(ref, ml, name, units, now)
                if stale:
                    self._name_alarm(key, ref, stale)
        self.unchecked[key] = unchecked
        if unchecked:
            logger.warning('%s: %d site(s) not checked (the MeasurementList request failed): %s', key, len(unchecked),
                           unchecked)  # fmt: skip
        return refused

    def record(self, key, ref, start=None, end=None) -> tuple:
        if self.cache_dir is None:
            msg = 'HilltopAdapter has no cache_dir: record (backfill) reads the raw cache'
            raise ValueError(msg)
        name = self._name_of(key, ref)
        ahead = cached_ahead(self.cache_dir, self.source.server, name, ref, self.clocks.get(str(ref)),
                             self.source.utc_offset, ignore_zeros=self._early_heartbeats(key, ref))  # fmt: skip
        if ahead is not None:  # the fetch withholds such a site; a backfill must not store it late either
            msg = (f'a cached reading is stamped {str(ahead[0])[:16]} UTC, after its fetch at '
                   f'{str(ahead[1])[:16]} UTC: its logger runs ahead of {self.CLOCK_REFERENCE}')  # fmt: skip
            self._clock_alarm(key, ref, msg)
            raise SiteRefused(msg)
        t, v, q = read_record(self.cache_dir, self.source.server, name, ref)
        t, v, q = self._true_times(ref, t, v, q)  # on true UTC first, then trimmed, as `fetch`
        keep = np.ones(t.size, bool)
        if start is not None:
            keep &= t >= np.datetime64(start, 'us')
        if end is not None:
            keep &= t <= np.datetime64(end, 'us')
        # the cache holds values as served times the unit table's factor; the site factor is applied here only
        return t[keep], v[keep] * site_factor(self.series[key], key, ref), q[keep]


def series_names(series: dict, key='?') -> list:
    """A series' measurement names in order of preference, each with its unit: ``[(name, units)]`` (0.13.0).

    ``SERIES[key]['measurement']`` is one name (a string, as before 0.13.0) or a list. A list entry is a name, in the
    series' ``units``, or ``{'name': ..., 'units': ...}`` for a name served in another unit (GWRC's
    ``Flow [Water Level for Small Streams]`` in ``l/s``). Refused: an empty list, a name given twice (Hilltop matches
    names regardless of case) and a unit not in ``UNITS``. The one reader of the key, so every path names the same
    measurements."""
    m = series.get('measurement')
    entries = [m] if isinstance(m, str) else list(m or ())
    if not entries:
        msg = f'series {key!r}: measurement needs a name or a list of names'
        raise ValueError(msg)
    out, seen = [], set()
    for e in entries:
        if isinstance(e, str):
            name, units = e, series.get('units')
        elif isinstance(e, dict) and 'name' in e and set(e) <= {'name', 'units'}:
            name, units = e['name'], e.get('units', series.get('units'))
        else:
            msg = f"series {key!r}: a measurement entry is a name or {{'name', 'units'}}, not {e!r}"
            raise TypeError(msg)
        if name.lower() in seen:
            msg = f'series {key!r}: measurement {name!r} is named twice'
            raise ValueError(msg)
        if UNITS.get(series.get('variable'), {}).get(units) is None:
            msg = f'series {key!r}: unit {units!r} of {name!r} is not in hilltop.UNITS for {series.get("variable")!r}'
            raise ValueError(msg)
        seen.add(name.lower())
        out.append((name, units))
    return out


def site_measurements(series: dict, key='?') -> dict:
    """A series' pins, ``SERIES[key]['site_measurements']`` (``{SiteID: name}``, 0.13.0), checked: a dict, each name
    one of the series' names (returned as the series spells it). For a site the order would give another sensor
    (WCRC's Karamea Rv @ Gorge WCRC: the encoder, its Primary, though bubbler 1 is listed first)."""
    val = series.get('site_measurements') or {}
    if not isinstance(val, dict):
        msg = f'series {key!r}: site_measurements needs a dict {{SiteID: name}}, not {val!r}'
        raise TypeError(msg)
    names = {n.lower(): n for n, _u in series_names(series, key)}
    out = {}
    for sid, name in val.items():
        if not isinstance(name, str) or name.lower() not in names:
            msg = (f'series {key!r}: site_measurements pins SiteID {sid!r} to {name!r}, not one of '
                   f'{list(names.values())}')  # fmt: skip
            raise ValueError(msg)
        out[str(sid)] = names[name.lower()]
    return out


def resolve(names, pins, listed, active=None) -> tuple:
    """THE choice of each site's measurement for a series that names several (0.13.0): one pure function, used by the
    assessment and recorded in ``stations.py`` (``MEASUREMENTS``); the adapter only follows the record.

    ``names``: the series' names in order of preference; ``pins``: ``{SiteID: name}``; ``listed``: ``{name: SiteIDs
    its SiteList lists with coordinates}``; ``active``: ``{name: SiteIDs whose cached record under it is active}``.
    Each listed site takes its pin, else the first name active for it, else the first name listing it. Returns
    ``({SiteID: {'name': chosen, 'listed': [names listing it, in order]}}, problems)``; a site pinned to a name that
    does not list it is a problem and is left out."""
    active = active or {}
    sids = set().union(*(set(s) for s in listed.values())) if listed else set()
    out, problems = {}, []
    for sid in sorted(sids, key=lambda x: (len(x), x)):
        listing = [n for n in names if sid in listed.get(n, ())]
        if sid in pins:
            if pins[sid] not in listing:
                problems.append(f'SiteID {sid!r} is pinned to {pins[sid]!r}, which does not list it (listed under '
                                f'{listing})')  # fmt: skip
                continue
            chosen = pins[sid]
        else:
            chosen = next((n for n in listing if sid in active.get(n, ())), listing[0])
        out[sid] = {'name': chosen, 'listed': listing}
    return out, problems


def unit_matches(row: dict, variable, units) -> bool:
    """Whether a MeasurementList row's unit converts as ``units`` does (0.13.0: by the unit table's factor, so
    ``m3/s`` matches ``m3/sec``; before, the strings had to be equal). The one comparison, in the daily check and in
    the cache command."""
    served = UNITS.get(variable, {}).get(row.get('Units'))
    return served is not None and served == UNITS[variable][units]


def site_rule(*, licences=(), unlicensed=(), authorities=(), unattributed=(), excluded=(), name_patterns=(),
              site_types=()):  # fmt: skip
    """A council's ``usable(site_id, site_list_row)`` from its decisions, so a council repo states them instead of
    coding them. A site is usable when it passes every criterion given:

    - ``excluded``: SiteIDs never used (third-party sites, study series, a site served in the wrong unit);
    - ``name_patterns``: regular expressions (``re.search`` on the SiteName) that refuse a site (MDC's bores, named
      by their well number, and its lakes);
    - ``site_types``: SiteType values that refuse a site (``SiteType`` is in ``SITE_PARAMETERS``);
    - the licence (with ``licences`` or ``unlicensed``): a ``DataLicense`` in ``licences``, or no ``DataLicense``
      and the SiteID in ``unlicensed`` (GDC: its own sites without the field, by its past permission);
    - the recording authority (with ``authorities`` or ``unattributed``): a ``RecordingAuthority1`` in
      ``authorities``, or none and the SiteID in ``unattributed`` (MDC: its own sites, two rain gauges without one).
    """
    lists = {'licences': licences, 'unlicensed': unlicensed, 'authorities': authorities, 'unattributed': unattributed,
             'excluded': excluded, 'name_patterns': name_patterns, 'site_types': site_types}  # fmt: skip
    for name, val in lists.items():  # ('12881') is a string, which would be taken apart character by character
        if isinstance(val, str):
            msg = f'site_rule({name}=...) needs a list or tuple, not the string {val!r} (one item needs a comma)'
            raise TypeError(msg)
    excluded, unlicensed, unattributed = set(map(str, excluded)), set(map(str, unlicensed)), set(map(str, unattributed))
    patterns = [re.compile(p) for p in name_patterns]
    by_licence, by_authority = bool(licences or unlicensed), bool(authorities or unattributed)

    def usable(site_id, row) -> bool:
        sid = str(site_id)
        if sid in excluded:
            return False
        name = row.get('SiteName') or ''
        if any(p.search(name) for p in patterns) or (row.get('SiteType') in site_types and row.get('SiteType')):
            return False
        if by_licence:
            lic = row.get('DataLicense')
            if not (lic in licences or (not lic and sid in unlicensed)):
                return False
        if by_authority:
            auth = row.get('RecordingAuthority1')
            if not ((auth in authorities) if auth else sid in unattributed):
                return False
        return True

    return usable


def site_excluded(series: dict, key='?') -> frozenset:
    """A series' per-series site exclusions, ``SERIES[key]['excluded']`` (SiteIDs), checked: a list or tuple, never a
    bare string. For a site whose one series is not wanted while its others are (GWRC's lake and wetland sites: the
    rain gauge is used, the lake level is not a river's stage). ``site_rule``'s ``excluded`` leaves a site out of
    every series. Honoured in ``HilltopAdapter.stations`` (and so in ``record``, ``check``, the cache command and the
    backfill) and in the assessment."""
    val = series.get('excluded') or ()
    if isinstance(val, str):
        msg = f'series {key!r}: excluded needs a list or tuple, not the string {val!r} (one item needs a comma)'
        raise TypeError(msg)
    return frozenset(map(str, val))


def site_factors(series: dict, key='?') -> dict:
    """A series' per-site unit corrections, ``SERIES[key]['site_factors']`` (``{SiteID: factor}``), checked: each
    factor a positive finite number. For a council that serves a site in another unit than its label says (MDC's
    Doctors Creek: L/s under ``m3/sec``, factor 0.001). The factor multiplies after the unit table, in ``fetch``,
    in ``record`` and in the assessment, so live runs, backfills and the site table agree."""
    out = {}
    for ref, f in (series.get('site_factors') or {}).items():
        try:
            x = float(f)
        except (TypeError, ValueError):
            x = float('nan')
        if not (np.isfinite(x) and x > 0):
            msg = f'series {key!r}: site_factors[{ref!r}] = {f!r} is not a positive finite number'
            raise ValueError(msg)
        out[str(ref)] = x
    return out


def site_factor(series: dict, key, ref) -> float:
    """The unit correction for one site (1.0 when none is configured)."""
    return site_factors(series, key).get(str(ref), 1.0)
