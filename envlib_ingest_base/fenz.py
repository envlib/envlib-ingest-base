"""FENZ fire-weather stations: the runner's adapter for Fire and Emergency New Zealand's station API, and a reader
of the predecessor system's (tethys's) FENZ history for backfills.

**The API** (hosted by NIWA). One site list, and per site one request that returns every variable for the last
24 hours (144 ten-minute slots, no date parameter, no quality codes). Requests carry the fire-weather website's
``Referer``; without it the API answers 401. A run therefore costs one request per site, whatever window it
publishes, and the runner's ``config.SOURCE_REACH_HOURS = 24`` keeps every window inside what is served.

**Operators.** Each site id ends in an operator suffix (``cust_hv``: FENZ; ``_nw``: NIWA; ``_ms``: MetService;
others are councils' stations relayed). The suffix decides the operator: the list's ``source_code`` is null on
many sites and wrong on some. An adapter accepts only the suffixes it is given (unknown suffixes are denied),
and the runner checks every ref again before any write (``config.ACCEPTED_SUFFIXES``).

**Co-located refs.** Some locations carry several refs (``ward_hv`` and ``ward_b_hv``). They serve identical
values (aliases); ``co_located`` maps each alias to the ref kept. An unconfigured collision is left out of the run
and reported by ``check``, because a ``station_id`` is its rounded location and two refs at one point cannot be
stored.

**tethys** (``Tethys``). The predecessor system's public bucket ``fire-emergency-nz`` holds hourly values since
2021 (and an older, gap-filled record that is never read) and 10-min values since 2025. ``record`` returns a
station's tethys 10-min readings from its first whole hour (the seam), and ``record_values`` tethys's hourly values
from ``HISTORY_FROM`` to that seam. Rain hours are kept only where tethys also holds an hourly temperature: tethys
stored 0.0 mm for hours when the station was down, and its means drop hours with no reading.

**FENZ's own archive** (``FenzArchiveAdapter``, 0.11.3). FENZ's dump of its station archive (2021-05-10: one CliDB
product per station and variable, from 1996 to 2021-05-05), read as raw readings for ``runner.backfill``: the ordinary
flag only, then the same snap, duplicate and lone-00:00 rules as the live and tethys paths.

**Dead sensors** (0.11.1). A dead sensor serves one value at exactly 00:00 UTC (13:00 NZDT, the fire-weather
"noon" hour) and nothing else. Such a lone 00:00 reading is dropped on the live and the tethys path alike
(``_drop_lone_noon``; air temperature, RH and wind speed only). A tethys 10-min record that does not exist (HTTP 404)
leaves the station's hourly values running to the end instead of refusing them.
"""

from __future__ import annotations

import datetime
import io
import json
import logging
import os
import time

import envlib
import numpy as np
import shapely
import urllib3
import zstandard
from scipy.io import netcdf_file

from envlib_ingest_base.runner import SeriesRefused, SourceAccessDenied, _alarm

logger = logging.getLogger(__name__)

API = 'https://api.niwa.co.nz/fireweather/publicdata/fire/site'
REFERER = 'https://fireweather.niwa.co.nz/'
TETHYS_URL = 'https://b2.tethys-ts.xyz/file/fire-emergency-nz/'
HISTORY_FROM = np.datetime64('2021-01-27T00:00', 'us')  # tethys began polling the API; older records are not
SNAP_S = 60  # tethys stamps within this of a 10-min boundary are snapped to it (late stamps reach +27 s)

#: id suffix -> operator. ``None`` = unknown. The suffix decides; ``source_code`` in the site list is unreliable.
OPERATORS = {
    'hv': 'fenz',
    'hvm': 'fenz-mobile',
    'nw': 'niwa',
    'ms': 'metservice',
    'hb': 'hawkes-bay',
    'gd': 'gisborne',
    'hz': 'horizons',
    'ak': 'auckland',
    'cf': None,
    'st': None,
}

_US = 'datetime64[us]'
#: The archive's ordinary ``dataFlags`` (with null ``QAFlags``): logger readings. ``73``/``5`` marks the daily noon
#: observation, ``QAFlags`` 2 a suspect value (the 2021 archive assessment, envlib-ingest-base ``planning/fenz.md``).
ARCHIVE_ORDINARY_FLAG = 68
_TEN_MIN_US = 600 * 1_000_000
_HOUR_US = 3600 * 1_000_000
_DAY_US = 86400 * 1_000_000
#: The API types the noon rule (``_drop_lone_noon``) judges: those whose dead sensors serve the lone 00:00 value. A dead
#: rain gauge, wind vane or soil probe serves none, so for them the rule would only remove real readings (plan review
#: fenz-step3-plan-1 for rain; code review fenz-step3-code-1 for direction).
NOON_RULE_TYPES = ('air_temperature', 'relative_humidity', 'wind_speed')


def _ceil_hour(t):
    i = int(np.datetime64(t, 'us').astype('int64'))
    return np.datetime64(-(-i // _HOUR_US) * _HOUR_US, 'us')


def suffix(ref: str) -> str | None:
    return ref.rsplit('_', 1)[1] if '_' in ref else None


def _point_key(lon, lat):
    return (round(float(lon), 5), round(float(lat), 5))


def _dedupe(t, v):
    """Sort; collapse exact duplicates; drop every copy of a stamp served with two different values."""
    if t.size == 0:
        return t, v
    o = np.argsort(t, kind='stable')
    t, v = t[o], v[o]
    same = np.concatenate([[False], (t[1:] == t[:-1]) & ((v[1:] == v[:-1]) | (np.isnan(v[1:]) & np.isnan(v[:-1])))])
    t, v = t[~same], v[~same]
    dup = np.concatenate([[False], t[1:] == t[:-1]])
    bad = dup | np.concatenate([dup[1:], [False]])
    if bad.any():
        logger.warning('dropped %d reading(s) at %d stamp(s) served with conflicting values', int(bad.sum()),
                       int(dup.sum()))  # fmt: skip
    return t[~bad], v[~bad]


def _drop_lone_noon(t, v, what):
    """Drop a reading stamped exactly 00:00:00 UTC that has no other reading within 60 min on either side. At a dead
    sensor the API (and so tethys) serves one value at 00:00 UTC, 13:00 NZDT, the fire-weather "noon" hour, and
    nothing else (Mike, 2026-12-02: a sensor failure). Only that stamp is judged: a general lone-reading rule also
    removed real readings at gappy loggers and changed hourly values (plan review fenz-step3-plan-1). ``t`` is
    sorted and unique, with NaNs already removed."""
    if t.size == 0:
        return t, v
    i = t.astype('int64')
    gap_l = np.diff(i, prepend=np.iinfo('int64').min // 2)
    gap_r = np.diff(i, append=np.iinfo('int64').max // 2)
    lone = (i % _DAY_US == 0) & (gap_l > _HOUR_US) & (gap_r > _HOUR_US)
    if lone.any():
        logger.info('%s: %d lone 00:00 UTC reading(s) dropped', what, int(lone.sum()))
    return t[~lone], v[~lone]


def _snap(t_us, what):
    """Stamps snapped to the 10-min grid within ``SNAP_S``; farther ones dropped. The API itself serves late
    stamps (up to +27 s seen in 2025), so the live path and the tethys path follow this one rule."""
    snapped = np.round(t_us / _TEN_MIN_US).astype('int64') * _TEN_MIN_US
    ok = np.abs(t_us - snapped) <= SNAP_S * 1_000_000
    if (~ok).any():
        logger.warning('%s: %d stamp(s) more than %d s off the 10-min grid dropped', what, int((~ok).sum()), SNAP_S)
    return snapped, ok


def _empty():
    return np.array([], _US), np.array([], 'float64'), np.array([], 'float64')


class FenzSource:
    """The API, cached per run: the site list once, each site's response once (a failure too, so a dead site
    costs one set of retries however many series read it). Sequential, with ``pause`` seconds between sites."""

    def __init__(self, *, user_agent='envlib-ingest', pause=1.0, retries=3, timeout=30.0, http=None):
        self.http = http or urllib3.PoolManager(timeout=urllib3.Timeout(connect=10.0, read=timeout))
        self.headers = {'User-Agent': user_agent, 'Referer': REFERER, 'Accept': 'application/json'}
        self.pause, self.retries = float(pause), int(retries)
        self._sites = None
        self._obs = {}
        self._last = 0.0

    def _get(self, url) -> dict:
        err = None
        for attempt in range(self.retries):
            try:
                r = self.http.request('GET', url, headers=self.headers, retries=False)
            except urllib3.exceptions.HTTPError as e:
                err = e
            else:
                if r.status in (401, 403):
                    msg = f'HTTP {r.status} from {url}: {r.data[:200]!r}'
                    raise SourceAccessDenied(msg)
                if r.status == 200:  # noqa: PLR2004
                    doc = json.loads(r.data)
                    if 'data' in doc:
                        return doc
                    err = RuntimeError(f'no "data" in the response from {url}')
                else:
                    err = RuntimeError(f'HTTP {r.status} from {url}')
            if attempt + 1 < self.retries:  # no wait after the last attempt
                time.sleep(min(20.0, 2.0 * (attempt + 1)))
        raise err

    def sites(self) -> list:
        if self._sites is None:
            self._sites = self._get(API)['data']
        return self._sites

    def observations(self, ref) -> dict:
        """``{type: (unit, times, values)}`` for one site, or the cached failure re-raised."""
        if ref not in self._obs:
            wait = self.pause - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            try:
                doc = self._get(f'{API}/{ref}/observedweather')
                out = {}
                for d in doc['data']:
                    obs = d.get('observations') or []
                    t = np.array([np.datetime64(o['date'].rstrip('Z'), 'us') for o in obs], _US)
                    v = np.array([_num(o.get('value')) for o in obs], 'float64')
                    out[d['type']] = (d.get('unit'), t, v)
                self._obs[ref] = out
            except SourceAccessDenied:
                raise
            except Exception as e:  # cached and re-raised for every series of this site
                self._obs[ref] = e
            finally:
                self._last = time.monotonic()
        res = self._obs[ref]
        if isinstance(res, Exception):
            raise res
        return res


def _convert(v, factor, offset):
    """``value x factor + offset``: served units to the envlib unit (degC to K is factor 1, offset 273.15)."""
    return v * float(1.0 if factor is None else factor) + float(0.0 if offset is None else offset)


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


def _name(s):
    """'Cust (HV)' -> 'Cust'."""
    s = (s or '').strip()
    return s[: s.rfind(' (')] if s.endswith(')') and ' (' in s else s


class FenzAdapter:
    """The runner's adapter (``runner.Adapter``) for one set of operators.

    ``series``: ``{key: {'type': API type, 'unit': the served unit expected, 'factor' and 'offset': to the envlib
    unit (``value x factor + offset``; defaults 1 and 0), 'tethys': {'hourly': tethys parameter key or None,
    'ten_min': key or None, 'from': ISO date or None, 'mask_by': key, list of keys, or None}, 'tethys_factor' and
    'tethys_offset': the same for tethys's values, which tethys already converted in part (wind in m/s)}}``.
    ``suffixes``: the accepted id suffixes (e.g. ``('hv',)``). ``co_located``: ``{alias: kept ref}``.
    ``retired``: ``{ref: {'lon', 'lat', 'name'}}``, history-only stations for backfills. ``extra_ids``:
    ``{ref: [tethys station_id, ...]}``, older tethys records that join a station (coordinate corrections, and
    retired refs at a live station's location). ``tethys``: a ``Tethys`` reader, needed by the backfills only.
    ``datasets``: ``{hourly dataset name: series key}``, which ``record_values`` needs to find a dataset's series.
    ``earlier_names``: ``{ref: [name, ...]}``, reviewed earlier refs that tethys's chunks at this station carry
    (``bottle_lake`` for ``bottle_lake_forest_hv``); a chunk written by any other ref is refused.
    """

    def __init__(
        self,
        source,
        series,
        *,
        suffixes,
        co_located=None,
        retired=None,
        extra_ids=None,
        tethys=None,
        datasets=None,
        earlier_names=None,
    ):
        self.source, self.series = source, series
        self.suffixes = tuple(suffixes)
        for key, spec in series.items():  # an empty list would switch the rain mask off without a word
            mask = (spec.get('tethys') or {}).get('mask_by')
            keys = (mask,) if isinstance(mask, str) else mask
            if mask is not None and (not keys or not all(isinstance(k, str) and k for k in keys)):
                msg = f'series {key!r}: mask_by must be a tethys key or a non-empty list of them, not {mask!r}'
                raise ValueError(msg)
        unknown = [s for s in self.suffixes if s not in OPERATORS or OPERATORS[s] is None]
        if unknown or 'hvm' in self.suffixes:
            msg = f'suffixes {unknown or ["hvm"]} are not a known fixed-station operator'
            raise ValueError(msg)
        self.co_located = dict(co_located or {})
        self.retired = dict(retired or {})
        self.extra_ids = {k: list(v) for k, v in (extra_ids or {}).items()}
        self.tethys = tethys
        self.datasets = dict(datasets or {})  # {hourly dataset name: series key}, for record_values
        self.earlier_names = {k: list(v) for k, v in (earlier_names or {}).items()}
        self._identity_ok = False
        self._tseries = {}
        self._ten = {}
        self._stations = None
        self._collisions = {}
        self._checked = False

    # --- the live API ---------------------------------------------------------------------------------------

    def _all_stations(self):
        if self._stations is None:
            st, by_point = {}, {}
            for r in self.source.sites():
                ref = r.get('id')
                if not ref or suffix(ref) not in self.suffixes or ref in self.co_located:
                    continue
                try:
                    lon, lat = float(r['longitude']), float(r['latitude'])
                except (TypeError, ValueError, KeyError):
                    logger.warning('fenz %s: no usable coordinates; left out', ref)
                    continue
                st[ref] = {'lon': lon, 'lat': lat, 'name': _name(r.get('name'))}
                by_point.setdefault(_point_key(lon, lat), []).append(ref)
            self._collisions = {k: sorted(v) for k, v in by_point.items() if len(v) > 1}
            for refs in self._collisions.values():  # unconfigured: neither can be stored; check() reports them
                logger.warning('fenz: refs %s share one location and none is configured in co_located; left out',
                               refs)  # fmt: skip
                for ref in refs:
                    st.pop(ref, None)
            self._stations = st
        return self._stations

    def stations(self, key) -> dict:  # noqa: ARG002 - the site list does not say which variables a site serves
        return dict(self._all_stations())

    def fetch(self, key, ref, start, end) -> tuple:
        cfg = self.series[key]
        obs = self.source.observations(ref)
        if cfg['type'] not in obs:
            return _empty()
        unit, t, v = obs[cfg['type']]
        if unit != cfg['unit']:
            msg = f"{cfg['type']} served in {unit!r}, config expects {cfg['unit']!r}"
            raise SeriesRefused(msg)
        what = f'fenz {ref} {cfg["type"]}'
        snapped, ok = _snap(t.astype('int64'), what)
        t = snapped.astype(_US)
        keep = ok & ~np.isnan(v)
        t, v = _dedupe(t[keep], v[keep])
        if cfg['type'] in NOON_RULE_TYPES:  # on the whole served 24 h, so a window edge never isolates a reading
            t, v = _drop_lone_noon(t, v, what)
        w = (t >= np.datetime64(start, 'us')) & (t <= np.datetime64(end, 'us'))
        t, v = t[w], _convert(v[w], cfg.get('factor'), cfg.get('offset'))
        return t, v, np.full(t.size, np.nan)

    def check(self, key, refs) -> dict:  # noqa: ARG002
        """Once per run: unconfigured collisions, and aliases whose values diverge from the ref kept. Both are
        alarmed; nothing is refused (an unconfigured collision is already left out of the run)."""
        if self._checked:
            return {}
        self._checked = True
        self._all_stations()
        for refs_ in self._collisions.values():
            _alarm('fenz:collision', ','.join(refs_), 'refs share one location; add them to co_located')
        kept = set(self._all_stations())
        served = {r.get('id') for r in self.source.sites()}
        for alias, ref in sorted(self.co_located.items()):
            if ref not in kept:
                if alias in served and ref not in served:  # the kept ref left the list: the station is not run
                    _alarm('fenz:kept-ref-gone', ref, f'{ref} left the site list while its alias {alias} is served')
                continue
            try:
                a, b = self.source.observations(alias), self.source.observations(ref)
            except Exception as e:  # a dead alias is not this run's problem
                logger.warning('fenz %s: alias check skipped: %s', alias, e)
                continue
            for typ, (_u, ta, va) in a.items():
                if typ not in b:
                    continue
                _ub, tb, vb = b[typ]
                common, ia, ib = np.intersect1d(ta, tb, return_indices=True)
                if common.size and not np.allclose(va[ia], vb[ib], equal_nan=True):
                    _alarm('fenz:alias', alias, f'{typ} differs from {ref}: the refs are no longer aliases')
                    break
        return {}

    # --- tethys history (backfills) -------------------------------------------------------------------------

    def _validate_identity(self):
        """The hand-reviewed tables, checked before any history is read (code review fenz-code-1): a ref that is
        both retired and live would read the retired location into the live row; an extra id that is another
        station's own id, or is listed under two refs, would copy that record in."""
        if self._identity_ok:
            return
        live = self._all_stations()
        both = sorted(set(self.retired) & set(live))
        if both:
            msg = f'refs both retired and live: {both}'
            raise ValueError(msg)
        own = {Tethys.station_id(s['lon'], s['lat']): r for r, s in {**self.retired, **live}.items()}
        seen = {}
        for ref, ids in self.extra_ids.items():
            for sid in ids:
                if sid in own and own[sid] != ref:
                    msg = f"extra_ids: {ref} lists {sid}, which is {own[sid]}'s own location"
                    raise ValueError(msg)
                if sid in seen:
                    msg = f'extra_ids: {sid} is listed under both {seen[sid]} and {ref}'
                    raise ValueError(msg)
                seen[sid] = ref
        self._identity_ok = True

    def retired_stations(self, key) -> dict:  # noqa: ARG002
        self._validate_identity()
        return {r: dict(s) for r, s in self.retired.items()}

    def _station_ids(self, ref):
        self._validate_identity()
        st = self._all_stations().get(ref) or self.retired.get(ref)
        if st is None:
            msg = f'{ref}: not a live or retired station'
            raise KeyError(msg)
        return [Tethys.station_id(st['lon'], st['lat']), *self.extra_ids.get(ref, [])]

    def _ten_min(self, key, ref):
        """The station's tethys 10-min readings for one series: NaNs removed and, for ``NOON_RULE_TYPES``, the lone
        00:00 UTC readings dropped (``_drop_lone_noon``). ``_seam`` and ``record`` both read this, so the seam and the
        readings agree."""
        k = (key, ref)
        if k not in self._ten:
            cfg = self.series[key]
            t, v = self._tethys_series(cfg['tethys']['ten_min'], ref)
            ok = ~np.isnan(v)
            t, v = t[ok], v[ok]
            if cfg['type'] in NOON_RULE_TYPES:
                t, v = _drop_lone_noon(t, v, f'tethys {ref} {cfg["type"]}')
            self._ten[k] = (t, v)
        return self._ten[k]

    def _seam(self, ref, key):
        """Where the as-given hourly values stop and the 10-min record starts, for this station and series: its
        first whole hour of tethys 10-min data, or the series' ``from`` cutoff when that is later (so the two
        backfills meet without a hole). None without any 10-min data, and None when an object of the 10-min record
        does not exist (HTTP 404), so the hourly values run on (napier_hv's 10-min temperature chunk is missing; plan
        review fenz-step3-plan-1). Only a 404: a transient error, an operator refusal or a length mismatch raises, so
        the station is skipped by name rather than given as-given values over its 10-min era (code review
        fenz-step3-code-1). ``record`` still refuses the missing record by name."""
        cfg = self.series[key]['tethys']
        if not cfg.get('ten_min'):
            return None
        try:
            t, _v = self._ten_min(key, ref)
        except TethysMissing as e:  # a 404 only: any other error or refusal skips the station by name
            logger.warning('fenz %s %s: the tethys 10-min record cannot be read (%s); the hourly values run to the '
                           'end', ref, key, e)  # fmt: skip
            return None
        if t.size == 0:
            return None
        seam = _ceil_hour(t[0])
        if cfg.get('from'):
            seam = max(seam, _ceil_hour(np.datetime64(cfg['from'], 'us')))
        return seam

    def _tethys_series(self, tkey, ref):
        if self.tethys is None:
            msg = 'no tethys reader: backfills need FenzAdapter(tethys=Tethys(...))'
            raise RuntimeError(msg)
        k = (tkey, ref)
        if k not in self._tseries:
            self._tseries[k] = self.tethys.series(tkey, self._station_ids(ref), accept=lambda c: self._accept(c, ref))
        return self._tseries[k]

    def _accept(self, chunk_ref, ref):
        """A tethys chunk's own ``ref`` (its last writer) must be this station: its ref, its name from before the
        API added suffixes (``kaiwhata`` for ``kaiwhata_hv``), one of its co-located aliases, or a reviewed
        earlier name (``earlier_names``). Anything else is refused, whatever its operator."""
        names = {ref, *self.earlier_names.get(ref, []), *(a for a, k in self.co_located.items() if k == ref)}
        if '_' in ref:
            names.add(ref.rsplit('_', 1)[0])
        return chunk_ref in names

    def record(self, key, ref, start=None, end=None) -> tuple:
        """tethys 10-min readings from the station's seam (its first whole hour), snapped to the grid."""
        cfg = self.series[key]['tethys']
        if not cfg.get('ten_min'):
            return _empty()
        t, v = self._ten_min(key, ref)
        lo = self._seam(ref, key)
        keep = np.ones(t.size, bool)
        if lo is not None:
            keep &= t >= lo
        if start is not None:
            keep &= t >= np.datetime64(start, 'us')
        if end is not None:
            keep &= t <= np.datetime64(end, 'us')
        s = self.series[key]
        t, v = t[keep], _convert(v[keep], s.get('tethys_factor'), s.get('tethys_offset'))
        return t, v, np.full(t.size, np.nan)

    def record_values(self, name, ref, start=None, end=None) -> tuple:  # noqa: ARG002 - one series per name
        """tethys's hourly values from ``HISTORY_FROM`` to the station's seam. With ``mask_by`` (rain), an hour
        is kept only where the station reported: one of the ``mask_by`` series holds a value in that hour and in
        both its neighbours."""
        key = self._key_for(name)
        cfg = self.series[key]['tethys']
        if not cfg.get('hourly'):
            return np.array([], _US), np.array([], 'float64'), '1h'
        t, v = self._tethys_series(cfg['hourly'], ref)
        keep = (t >= HISTORY_FROM) & ~np.isnan(v)
        seam = self._seam(ref, key)
        if seam is not None:
            keep &= t < seam
        s = self.series[key]
        t, v = t[keep], _convert(v[keep], s.get('tethys_factor'), s.get('tethys_offset'))
        mask = cfg.get('mask_by')
        if mask:
            # tethys stored 0.0 mm for hours when the station was down. Its hourly means drop hours with no
            # reading but bridge a 1-2 h gap, so an hour is kept only when it AND both neighbours hold a value of
            # one of the mask series (Mike, code review fenz-code-1). Several series (0.11.2: temperature, RH and
            # wind): a dead temperature probe alone does not mean the station was down (plan review
            # fenz-step4-plan-1: hanmer_forest_nw lost a third of its rain to a temperature-only mask).
            keys = (mask,) if isinstance(mask, str) else tuple(mask)
            parts = []
            for k in keys:
                tm, vm = self._tethys_series(k, ref)
                parts.append(tm[~np.isnan(vm)])
            reported = np.unique(np.concatenate(parts))
            hour = np.timedelta64(1, 'h')
            ok = np.isin(t, reported) & np.isin(t - hour, reported) & np.isin(t + hour, reported)
            if (~ok).any():
                logger.info('fenz %s %s: %d hour(s) when the station did not report (%s) left out', name, ref,
                            int((~ok).sum()), ', '.join(keys))  # fmt: skip
            t, v = t[ok], v[ok]
        return t, v, '1h'

    def _key_for(self, name):
        if name not in self.datasets:
            msg = f'{name}: not in FenzAdapter(datasets=...)'
            raise KeyError(msg)
        return self.datasets[name]


class FenzArchiveAdapter:
    """FENZ's own station archive (a dump of 2021-05-10: one CliDB product per station and variable, one JSON file
    each), as the runner's history source for ``runner.backfill`` (0.11.3). It holds no identity logic: the caller's
    tables decide every mapping.

    ``series``: as ``FenzAdapter``'s (``'type'``, ``'factor'``, ``'offset'``), plus ``'archive_factor'`` and
    ``'archive_offset'`` where the archive's unit differs from the API's (wind speed: m/s in the archive, kph from the
    API). ``ids``: ``{ref: CliDB id}`` (``'CLIDB_39797'`` or ``'41.21445S 173.62416E V1.0'``); each must be a station
    in ``stations`` or ``retired``, and no id may serve two refs. ``files``: ``{series key: (folder, measurement)}``,
    literal, because the archive's names are irregular (the folder ``CLiDB precipitation_amout`` holds
    ``CliDB precipitation_amount+<id>.json``).

    ``record(key, ref, start=None, end=None)`` returns ``(times, values, quality codes)`` in the envlib unit, quality
    codes NaN. The rules, in this order (plan review fenz-archive-plan-1; only orders 1-before-4 and 1-before-5 change
    real results, and the tests pin both):

    1. keep only the ordinary flag: ``dataFlags`` 68 with null ``QAFlags`` and a value. This drops the daily noon
       observations (``73``/``5``, a separate measurement), suspect values (``QAFlags`` 2) and the rare others;
    2. convert to the envlib unit;
    3. ``_snap`` to the 10-min grid (within ``SNAP_S``; farther stamps are dropped and logged);
    4. ``_dedupe`` (conflicting copies of a stamp are all dropped). After step 1, so a logger reading that shares
       00:00 with a noon observation survives;
    5. ``_drop_lone_noon`` for ``NOON_RULE_TYPES``, judged on logger readings only and on the whole record;
    6. the window ``[start, end]``.

    A ref with no file, or a file with no readings, returns an empty record. ``counts[key]`` totals what each rule
    dropped (each station counted once), for the provenance record.
    """

    def __init__(self, archive_dir, series, *, ids, stations, retired=None, files):
        self.root = os.path.expanduser(str(archive_dir))
        self.series = series
        self.ids = dict(ids)
        self._stations = {r: dict(s) for r, s in stations.items()}
        self._retired = {r: dict(s) for r, s in (retired or {}).items()}
        self.files = {k: tuple(v) for k, v in files.items()}
        both = sorted(set(self._stations) & set(self._retired))
        if both:
            msg = f'refs both live and retired: {both}'
            raise ValueError(msg)
        shared = sorted(i for i in set(self.ids.values()) if list(self.ids.values()).count(i) > 1)
        if shared:  # one archive file read into two rows
            msg = f'archive ids given to more than one ref: {shared}'
            raise ValueError(msg)
        unlisted = sorted(set(self.ids) - set(self._stations) - set(self._retired))
        if unlisted:
            msg = f'archive ids for refs that are not a listed station: {unlisted}'
            raise ValueError(msg)
        missing = sorted({f for f, _m in self.files.values() if not os.path.isdir(os.path.join(self.root, f))})
        if missing:  # a misspelt folder would make every station an empty record
            msg = f'archive folder(s) not found under {self.root}: {missing}'
            raise ValueError(msg)
        self.counts = {}
        self._cache = (None, None)  # ((key, ref), (t, v)): the current station only
        self._counted = set()

    def stations(self, key) -> dict:  # noqa: ARG002 - one station list for every series
        return {r: dict(s) for r, s in self._stations.items()}

    def retired_stations(self, key) -> dict:  # noqa: ARG002
        return {r: dict(s) for r, s in self._retired.items()}

    def _path(self, key, ref):
        if ref not in self.ids:
            msg = f'{ref}: not in the archive ids'
            raise KeyError(msg)
        if key not in self.files:
            msg = f'{key}: no archive file for this series'
            raise KeyError(msg)
        folder, meas = self.files[key]
        return os.path.join(self.root, folder, f'{meas}+{self.ids[ref]}.json')

    def _read(self, path):
        """The file's readings as arrays: ``(times us, values, dataFlags, QAFlags)``; flags -1 where null."""
        with open(path) as f:
            doc = json.load(f)
        products = doc.get('Products') or []
        if len(products) != 1:
            msg = f'{path}: {len(products)} products, expected one'
            raise ValueError(msg)
        data = products[0].get('data') or []
        stamps = [r['tupleTime'] for r in data]
        bad = [s for s in stamps if not s.endswith('+00:00')]
        if bad:
            msg = f'{path}: {len(bad)} stamp(s) not in UTC, e.g. {bad[0]!r}'
            raise ValueError(msg)
        t = np.array([s[:-6] for s in stamps], 'datetime64[us]')
        v = np.array([np.nan if r['value'] is None else r['value'] for r in data], 'float64')
        df = np.array([-1 if r['dataFlags'] is None else r['dataFlags'] for r in data], 'int64')
        qa = np.array([-1 if r['QAFlags'] is None else r['QAFlags'] for r in data], 'int64')
        return t, v, df, qa

    def _readings(self, key, ref):
        if self._cache[0] == (key, ref):
            return self._cache[1]
        path = self._path(key, ref)
        what = f'fenz archive {ref} {key}'
        if not os.path.exists(path):
            logger.info('%s: no archive file', what)
            t, v = np.array([], _US), np.array([], 'float64')
        else:
            t, v, df, qa = self._read(path)
            n = self.counts.setdefault(key, {})
            first = (key, ref) not in self._counted
            self._counted.add((key, ref))
            ordinary = (df == ARCHIVE_ORDINARY_FLAG) & (qa == -1)
            if first:
                for a, b in sorted(set(zip(df[~ordinary].tolist(), qa[~ordinary].tolist(), strict=True))):
                    name = f'flag {"null" if a == -1 else a}/{"null" if b == -1 else b}'
                    n[name] = n.get(name, 0) + int(((df == a) & (qa == b)).sum())
            keep = ordinary & ~np.isnan(v)  # 1. the ordinary flag
            s = self.series[key]
            factor = s['archive_factor'] if 'archive_factor' in s else s.get('factor')
            offset = s['archive_offset'] if 'archive_offset' in s else s.get('offset')
            t, v = t[keep], _convert(v[keep], factor, offset)  # 2. the envlib unit
            snapped, ok = _snap(t.astype('int64'), what)  # 3. the 10-min grid
            t, v = snapped[ok].astype(_US), v[ok]
            n_snapped = t.size
            t, v = _dedupe(t, v)  # 4. conflicting copies
            n_deduped = t.size
            if s['type'] in NOON_RULE_TYPES:  # 5. lone 00:00 readings, on the whole record
                t, v = _drop_lone_noon(t, v, what)
            if first:
                for name, k in (('off grid', int((~ok).sum())), ('duplicates', n_snapped - n_deduped),
                                ('lone 00:00', n_deduped - t.size), ('kept', t.size)):  # fmt: skip
                    if k:
                        n[name] = n.get(name, 0) + k
        self._cache = ((key, ref), (t, v))
        return t, v

    def record(self, key, ref, start=None, end=None) -> tuple:
        t, v = self._readings(key, ref)
        keep = np.ones(t.size, bool)
        if start is not None:
            keep &= t >= np.datetime64(start, 'us')
        if end is not None:
            keep &= t <= np.datetime64(end, 'us')
        return t[keep], v[keep], np.full(int(keep.sum()), np.nan)


class TethysMissing(FileNotFoundError):  # noqa: N818 - named for what it means, as runner.SeriesRefused
    """A tethys object that does not exist (HTTP 404)."""


class TethysUnavailable(RuntimeError):  # noqa: N818
    """A tethys object that could not be read: an HTTP status other than 200 or 404, after the retries for a
    transient one (5xx, 429), or a connection failure."""


class Tethys:
    """A plain-HTTP reader of the public tethys bucket (no tethysts, which pins pandas below 2). Objects are
    cached on disk, so a backfill resumes without re-downloading.

    ``series(param_key, station_ids, accept=)`` returns one station's values: every chunk of every station_id
    given, decoded, stamps snapped to the 10-min grid (within ``SNAP_S``), conflicting duplicates dropped. Each
    chunk's own ``ref`` must pass ``accept`` (the operator check), and each station's decoded length must equal
    the station list's ``dimensions.time`` (manifests omit some stations; their chunks are found by key)."""

    def __init__(self, cache_dir, base_url=TETHYS_URL, http=None, *, retries=4, backoff=2.0):
        self.cache_dir = os.path.expanduser(str(cache_dir))
        self.base = base_url.rstrip('/') + '/'
        self.http = http or urllib3.PoolManager(timeout=urllib3.Timeout(connect=10.0, read=120.0))
        self.retries, self.backoff = int(retries), float(backoff)
        self.z = zstandard.ZstdDecompressor()
        self._ds = None
        self._stations = {}
        self._manifest = {}

    @staticmethod
    def station_id(lon, lat) -> str:
        return envlib.compute_station_id(shapely.Point(float(lon), float(lat)))

    def _raw(self, key) -> bytes:
        path = os.path.join(self.cache_dir, key)
        if os.path.exists(path):
            with open(path, 'rb') as f:
                return f.read()
        r = self._get(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.part'
        with open(tmp, 'wb') as f:
            f.write(r.data)
        os.replace(tmp, path)
        return r.data

    def _get(self, key):
        """GET one object: a 404 raises ``TethysMissing``; a 5xx, a 429 or a connection failure is retried with
        backoff (a backfill session reads thousands of objects); any other status raises ``TethysUnavailable``."""
        err = None
        for attempt in range(self.retries):
            try:
                r = self.http.request('GET', self.base + key, headers={'User-Agent': 'envlib-ingest'})
            except urllib3.exceptions.HTTPError as e:
                err = TethysUnavailable(f'{type(e).__name__} for {key}: {e}')
            else:
                if r.status == 200:  # noqa: PLR2004
                    return r
                if r.status == 404:  # noqa: PLR2004
                    msg = f'HTTP 404 for {key}'
                    raise TethysMissing(msg)
                err = TethysUnavailable(f'HTTP {r.status} for {key}')
                if r.status != 429 and r.status < 500:  # noqa: PLR2004 - a permanent refusal (403, say)
                    raise err
            if attempt + 1 < self.retries:
                time.sleep(self.backoff * (attempt + 1))
        raise err

    def _json(self, key):
        return json.loads(self.z.decompress(self._raw(key), max_output_size=1 << 31))

    def datasets(self) -> dict:
        """``{'<parameter>|<feature>|<statistic>|<frequency>': dataset dict}``."""
        if self._ds is None:
            self._ds = {f"{d['parameter']}|{d['feature']}|{d['aggregation_statistic']}|{d['frequency_interval']}": d
                        for d in self._json('tethys/v4.datasets.json.zst')}  # fmt: skip
        return self._ds

    def _version(self, ds_id):
        vs = self._json(f'tethys/v4/{ds_id}.versions.json.zst')
        v = max(vs, key=lambda x: x['version_date'])['version_date']
        return datetime.datetime.fromisoformat(v.replace('Z', '')).strftime('%Y%m%dT%H%M%SZ')

    def stations(self, param_key) -> dict:
        """``{station_id: station dict}`` for one dataset."""
        if param_key not in self._stations:
            d = self.datasets()[param_key]
            vk = self._version(d['dataset_id'])
            listed = self._json(f"tethys/v4/{d['dataset_id']}/{vk}.stations.json.zst")
            self._stations[param_key] = (vk, {s['station_id']: s for s in listed})
        return self._stations[param_key][1]

    def _own_chunks(self, param_key, station_id) -> list:
        """The chunk keys this dataset's manifest lists for a station."""
        if param_key not in self._manifest:
            d = self.datasets()[param_key]
            self.stations(param_key)
            vk = self._stations[param_key][0]
            by = {}
            for c in self._json(f"tethys/v4/{d['dataset_id']}/{vk}.results_chunks.json.zst"):
                by.setdefault(c['station_id'], []).append(c['key'])
            self._manifest[param_key] = by
        return self._manifest[param_key].get(station_id, [])

    def _chunks(self, param_key, station_id) -> list:
        own = self._own_chunks(param_key, station_id)
        if own:
            return own
        # a station the list holds but the manifest omits (the hourly RH manifest omits 181): its chunks exist
        # under a sibling dataset's chunk keys (same frequency), with this dataset's id. The length check in
        # `series` refuses the result if they do not hold this station's record.
        d = self.datasets()[param_key]
        for other, od in self.datasets().items():
            if other != param_key and od['frequency_interval'] == d['frequency_interval']:
                sib = self._own_chunks(other, station_id)
                if sib:
                    return [k.replace(od['dataset_id'], d['dataset_id']) for k in sib]
        return []

    def _read_chunk(self, key):
        b = self._raw(key)
        if key.endswith('.zst'):
            b = self.z.decompress(b, max_output_size=1 << 33)
        f = netcdf_file(io.BytesIO(b), mmap=False)
        ref = b''.join(f.variables['ref'][0]).decode().strip('\x00 ')
        par = [k for k, v in f.variables.items() if 'time' in v.dimensions and k not in ('time', 'modified_date',
                                                                                         'quality_code')]  # fmt: skip
        if len(par) != 1:
            msg = f'{key}: expected one data variable, found {par}'
            raise ValueError(msg)
        var = f.variables[par[0]]
        a = np.asarray(var[:], dtype='float64').reshape(-1)
        fill = getattr(var, '_FillValue', None)
        if fill is not None:
            a[a == float(fill)] = np.nan
        scale = float(getattr(var, 'scale_factor', 1.0))
        a = a * scale + float(getattr(var, 'add_offset', 0.0))
        if scale < 1:  # int16 * 0.1 is 8.000000000000002: round to the packing's own decimals
            a = np.round(a, round(-np.log10(scale)))
        tvar = f.variables['time']
        days = np.asarray(tvar[:], dtype='float64')
        tfill = getattr(tvar, '_FillValue', None)
        ok = np.isfinite(days) if tfill is None else np.isfinite(days) & ~np.isclose(days, float(tfill), rtol=0, atol=1)
        a = a[: days.size]
        t_us = np.round(days[ok] * 86400.0 * 1e6).astype('int64')
        return ref, t_us, a[ok]

    def series(self, param_key, station_ids, *, accept) -> tuple:
        stations = self.stations(param_key)
        ts, vs = [], []
        for sid in station_ids:
            st = stations.get(sid)
            if st is None:
                continue
            n = 0
            for key in self._chunks(param_key, sid):
                ref, t_us, a = self._read_chunk(key)
                if not accept(ref):
                    msg = f'{param_key} {sid}: a chunk written by ref {ref!r}, not an accepted operator; refused'
                    raise RuntimeError(msg)
                ts.append(t_us)
                vs.append(a)
                n += t_us.size
            want = int(st['dimensions']['time'])
            if n != want:
                msg = f'{param_key} {sid}: read {n} stamps, the station list says {want}; refused'
                raise RuntimeError(msg)
        if not ts:
            return np.array([], _US), np.array([], 'float64')
        t_us, v = np.concatenate(ts), np.concatenate(vs)
        snapped, ok = _snap(t_us, f'tethys {param_key}')
        t, v = _dedupe(snapped[ok].astype(_US), v[ok])
        return t, v
