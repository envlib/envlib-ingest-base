"""SOS sources (0.15.0): councils that publish Aquarius through a 52North SOS 2.0 server (BOPRC, ORC).

An SOS source sits behind the Hilltop council machinery (``hilltop_council``'s cache, assess, stations and overlap, and
``hilltop.HilltopAdapter``) by implementing the same small source protocol (``hilltop.HilltopSource`` is the other
implementation; README "SOS sources"). ThinSOS's ``SOSish`` makes the requests and reads both of the server's answer
shapes. Here:

- A **measurement name** is Aquarius's ``<Parameter>.<Label>`` (``Discharge.Primary``) and a site's offering is
  ``<name>@<SiteID>``. A series may name several (0.13.0 name lists and pins), as a Hilltop series does.
- **Sites** come from one GetDataAvailability (the listing) and one GetFeatureOfInterest per source. A feature's point
  is served latitude first; ``[0, 0]`` or a point out of range is "no coordinates". ``SiteName`` is the full served
  name, which carries the identifier in brackets and is unique; ``SosAdapter.stations`` strips that bracket.
- **The listing is a snapshot** refreshed by the server now and then (weeks behind the data at ORC on 2026-12-20). Its
  end is never used: a measurement row's ``To`` is None, so the cache's window ends at now + ``REQUEST_AHEAD``. An
  offering the listing does not yet show is not discovered until it does.
- **Units are checked on every answer.** The listing carries none, so each GetObservation answer's ``uom`` (every row)
  must match the series' configured unit by its factor (``hilltop.unit_matches``); otherwise the series is refused for
  the run (``runner.SeriesRefused``). This holds for the runner's fetch and for the cache (``hilltop_council``'s
  ``cache_jobs`` puts the configured unit in the row), so a backfill never stores what an update refuses.
- **Readings:** ``time`` (UTC; ThinSOS refuses a stamp without ``Z``); ``'EMPTY'`` marks a gap and is dropped (counted
  in ``empty_dropped``); no quality codes (NaN). Gap handling is the resampler's: an event series' ``max_gap`` must be
  short enough that a marked gap stays missing (ORC: at most 90 min), and a mean bridges a marked gap shorter than
  three local medians (a documented limit).
"""

from __future__ import annotations

import logging
import types
import urllib.parse

import numpy as np
import pandas as pd
import urllib3
from thinsos import SOSError, SOSish

from envlib_ingest_base import hilltop
from envlib_ingest_base.runner import SeriesRefused

logger = logging.getLogger(__name__)

PIECE_DAYS = 31  # a request costs about 4 s whatever its length (probe, 2026-12-20); 31 days of 1-min data is 45k rows
TIMEOUT = 60  # seconds per attempt; a healthy request takes 4-6 s
RETRIES = 1  # two attempts: a server that accepts and never answers costs about 2 min per request, not 8
EMPTY = 'EMPTY'
# a failed request: ThinSOS's own errors, and urllib3's after its retries (a hung server; review sos-adapter-code-1,
# finding H), all reported as hilltop.FetchError
FAILURES = (SOSError, urllib3.exceptions.HTTPError)


def server_key(base_url) -> str:
    """The cache key of an SOS server: host and path (``orc52north.orc.govt.nz_service``)."""
    u = urllib.parse.urlsplit(base_url)
    return f'{u.netloc}{u.path}'.strip('/').replace('/', '_')


def point(lat, lon):
    """``(lat, lon)`` as floats, or None when the point is unusable: not finite, outside +/-90 or +/-180, or ``[0, 0]``
    (the placeholder both servers serve for a site without a location)."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (np.isfinite(lat) and np.isfinite(lon)) or abs(lat) > 90 or abs(lon) > 180 or (lat == 0 and lon == 0):  # noqa: PLR2004
        return None
    return lat, lon


def strip_id(name, site_id) -> str:
    """The served name without its trailing `` (<SiteID>)`` (exactly that bracket: a name's own brackets stay)."""
    suffix = f' ({site_id})'
    return name[: -len(suffix)] if name and name.endswith(suffix) else name


class SosSource:
    """One 52North SOS server, read by offering through ThinSOS. Implements the council source protocol (module
    docstring); makes no request until it is first used, then one listing and one feature list per instance."""

    KIND = 'sos'
    UNITS_PER_RESPONSE = True  # the unit is known only from each answer: hilltop_council.cache_jobs passes it in

    def __init__(self, base_url, *, timeout=TIMEOUT, retries=RETRIES, max_consecutive_failures=3, hooks=None):
        self.base_url = base_url
        self.server = server_key(base_url)
        self.utc_offset = '+00:00'
        self._offset = np.timedelta64(0, 'us')
        self.timeout = timeout
        self.retries = retries
        self.max_consecutive_failures = max_consecutive_failures
        hook = (hooks or {}).get('response')
        self._hooks = [] if hook is None else list(hook) if isinstance(hook, (list, tuple)) else [hook]
        self.empty_dropped = 0
        self._sos = None
        self._features = None
        self._ids = None

    # --- the server --------------------------------------------------------------------------------------------

    def _on_response(self, resp):
        # the hooks are requests-style (hilltop_council.Traffic reads .content)
        for h in self._hooks:
            h(types.SimpleNamespace(content=resp.data or b'', status_code=resp.status))

    def client(self) -> SOSish:
        if self._sos is None:
            try:
                self._sos = SOSish(self.base_url, timeout=self.timeout, retries=self.retries,
                                   on_response=self._on_response)  # fmt: skip
            except FAILURES as e:
                msg = f'{self.server}: the availability listing failed: {e}'
                raise hilltop.FetchError(msg) from e
        return self._sos

    def listing(self) -> pd.DataFrame:
        """The availability listing (one row per offering), as served once per source."""
        return self.client().data_availability

    def features(self) -> dict:
        """``{SiteID: {'SiteName', 'lat', 'lon'}}`` for every feature; ``lat``/``lon`` None when unusable
        (``point``)."""
        if self._features is None:
            try:
                df = self.client().get_foi()
            except FAILURES as e:
                msg = f'{self.server}: the feature list failed: {e}'
                raise hilltop.FetchError(msg) from e
            out = {}
            for rec in df.to_dict('records'):
                p = point(rec.get('lat'), rec.get('lon'))
                out[str(rec['identifier'])] = {'SiteName': rec.get('name'), 'lat': None if p is None else p[0],
                                               'lon': None if p is None else p[1]}  # fmt: skip
            names = {}
            for sid, f in out.items():
                names.setdefault(f['SiteName'], []).append(sid)
            self._ids = names
            self._features = out
        return self._features

    def _site_id(self, site_name) -> str:
        self.features()
        ids = self._ids.get(site_name, [])
        if len(ids) != 1:
            msg = f'{site_name!r}: {"no" if not ids else len(ids)} feature(s) by that name'
            raise hilltop.SiteRefused(msg)
        return ids[0]

    # --- the source protocol ------------------------------------------------------------------------------------

    def site_rows(self, name) -> tuple[dict, list, list]:
        """The sites with an offering ``<name>@<SiteID>``, in Hilltop's shape: ``(rows, no_coordinates, problems)``.
        A row holds ``SiteName`` (the full served name), ``lat``, ``lon``, ``SiteID`` and Hilltop's other SiteList
        fields as None. A site without a usable point is named in ``no_coordinates``; a SiteName shared by several
        identifiers is a problem (each such site is left out, as a shared Hilltop SiteID is)."""
        prefix = f'{name}@'
        offered = sorted({o[len(prefix):] for o in self.listing()['offering'] if o.startswith(prefix)})
        feats = self.features()
        rows, no_coords, problems = {}, [], []
        for sid in offered:
            f = feats.get(sid)
            if f is None or f['lat'] is None:
                no_coords.append(f['SiteName'] if f else sid)
                continue
            row = dict.fromkeys(hilltop.SITE_PARAMETERS) | {'SiteName': f['SiteName'], 'lat': f['lat'],
                                                              'lon': f['lon'], 'SiteID': sid}  # fmt: skip
            if len(self._ids.get(f['SiteName'], [])) > 1:
                problems.append({'message': f'SiteName {f["SiteName"]!r} is shared by SiteIDs '
                                            f'{self._ids[f["SiteName"]]}', 'site_id': sid, 'rows': [row]})  # fmt: skip
                continue
            rows[sid] = row
        if no_coords:
            logger.info('%s: %d site(s) without a usable point left out: %s', name, len(no_coords), no_coords)
        return rows, no_coords, problems

    def sites(self, name) -> tuple[dict, list]:
        rows, no_coords, problems = self.site_rows(name)
        if problems:
            raise ValueError(problems[0]['message'])
        return rows, no_coords

    def measurement_list(self, site_name) -> list:
        """The listing's rows for the site (no request)."""
        sid = self._site_id(site_name)
        lst = self.listing()
        return lst[lst['offering'].str.endswith(f'@{sid}')].to_dict('records')

    def measurement(self, site_name, name, *, variable=None, statistic=None, ml=None) -> dict:  # noqa: ARG002
        """The measurement row for ``name`` at the site, from the listing: ``MeasurementName``, ``From``; ``To``,
        ``Units`` and ``factor`` None (the listing's end is a snapshot and it carries no unit: ``cache_jobs`` adds the
        configured unit and each answer is checked against it). ``SiteRefused`` when the site has no such offering."""
        sid = self._site_id(site_name)
        offering = f'{name}@{sid}'
        rows = [r for r in (ml if ml is not None else self.measurement_list(site_name)) if r['offering'] == offering]
        if not rows:
            msg = f'{site_name!r}: no offering {offering!r} in the listing'
            raise hilltop.SiteRefused(msg)
        return {'MeasurementName': name, 'offering': offering, 'From': rows[0]['fromDate'], 'To': None,
                'Units': None, 'factor': None}  # fmt: skip

    def fetch_piece(self, site_name, row, start, end, *, include_end=True) -> tuple:
        """One GetObservation over ``[start, end]`` (UTC; both ends are served). Returns ``(times, values, quality,
        n_conflicts)`` like ``HilltopSource.fetch_piece``. Every row's ``uom`` must match ``row['units']`` (else
        ``SeriesRefused``); ``'EMPTY'`` is dropped; another non-numeric value refuses the answer."""
        units, variable = row.get('units'), row.get('variable')
        if units is None or variable is None:
            msg = f'{row.get("MeasurementName")!r}: the row carries no configured unit; an answer cannot be checked'
            raise ValueError(msg)
        offering = f'{row["MeasurementName"]}@{self._site_id(site_name)}'
        try:
            df = self.client().get_observation(offering, pd.Timestamp(start), pd.Timestamp(end), dedupe=False)
        except FAILURES as e:
            msg = f'{offering} {start}..{end}: {e}'
            raise hilltop.FetchError(msg) from e
        if df.empty:
            return hilltop._empty_piece()
        for u in sorted(set(df['uom'].astype(str))):
            if not hilltop.unit_matches({'Units': u}, variable, units):
                msg = f'{offering}: served in {u!r}, config expects {units!r}'
                raise SeriesRefused(msg)
        res = df['result']
        empty = res.astype(str) == EMPTY
        num = pd.to_numeric(res[~empty], errors='coerce')
        if num.isna().any():
            bad = res[~empty][num.isna()].iloc[0]
            msg = f'{offering}: a value that is neither a number nor {EMPTY!r}: {bad!r}'
            raise hilltop.FetchError(msg)
        n_empty = int(empty.sum())
        if n_empty:
            self.empty_dropped += n_empty
            logger.info('%s: %d %r marker(s) dropped (gaps the council marked)', offering, n_empty, EMPTY)
        t = df['time'][~empty].dt.tz_convert('UTC').dt.tz_localize(None).to_numpy().astype(hilltop._US)
        v = num.to_numpy(dtype='float64') * float(row['factor'])
        q = np.full(t.size, np.nan)
        keep = np.isfinite(v)
        if not include_end:
            keep &= t < np.datetime64(end, 'us')
        return hilltop._dedupe(t[keep], v[keep], q[keep])

    def _pieces(self, site_name, row, start, end, *, now=None):  # noqa: ARG002 - the protocol's signature
        """Yield ``(a, b, t, v, q, n_conflicts)`` per piece of at most ``PIECE_DAYS`` over ``[start, end]``."""
        a = np.datetime64(start, 's').astype('datetime64[us]')
        end = np.datetime64(end, 's').astype('datetime64[us]')
        while a <= end:
            b = min(a + np.timedelta64(PIECE_DAYS, 'D'), end)
            last = b == end
            t, v, q, nc = self.fetch_piece(site_name, row, a, b, include_end=last)
            yield a, b, t, v, q, nc
            if last:
                break
            a = b

    def fetch(self, site_name, row, start, end) -> tuple:
        """All readings in ``[start, end]`` (UTC). Returns ``(times, values, quality, n_conflicts)``."""
        parts = list(self._pieces(site_name, row, start, end))
        if not parts:
            return hilltop._empty_piece()
        t = np.concatenate([p[2] for p in parts])
        v = np.concatenate([p[3] for p in parts])
        q = np.concatenate([p[4] for p in parts])
        return t, v, q, sum(p[5] for p in parts)

    @staticmethod
    def requests_for(_rate_per_day, days) -> int:
        """The GetObservation requests ``fetch`` makes for ``days`` (for the cache estimate)."""
        return max(1, int(np.ceil(days / PIECE_DAYS)))


class SosAdapter(hilltop.HilltopAdapter):
    """``runner.Adapter`` for one SOS server: ``HilltopAdapter`` (discovery, the recorded name per site and its alarms,
    the future-reading rule, ``record`` from the cache) with two differences. ``check`` makes no request and refuses
    nothing: the unit is checked on every answer and the listing on every run, and the listing's snapshot cannot show
    that a recorded name stopped while another runs (a documented limit). ``stations`` strips the `` (<SiteID>)`` the
    served names end with."""

    CLOCK_REFERENCE = 'real time (the server stamps UTC: a logger or server clock fault)'

    def __init__(self, source, series, **kwargs):
        super().__init__(source, series, **kwargs)
        if self.clocks:  # a clock table would re-read `Z` stamps as another zone (review sos-adapter-code-1, finding G)
            msg = 'an SOS source serves UTC: SITE_CLOCKS does not apply (remove it from config)'
            raise ValueError(msg)

    def stations(self, key) -> dict:
        out = super().stations(key)
        for sid, s in out.items():
            s['name'] = strip_id(s['name'], sid)
        return out

    def check(self, key, refs, now=None) -> dict:  # noqa: ARG002 - the adapter protocol's signature
        self.unchecked[key] = []
        return {}
