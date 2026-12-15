"""Source-agnostic resampling of irregular / gappy station telemetry to a fixed cadence.

Three statistics, matching the physical measurement types:

- ``'mean'`` (instantaneous signals: river stage, flow) -> an **exact trapezoidal
  time-weighted mean**. The signal is treated as piecewise-linear between consecutive
  observations; each output interval's value is the time-integral of that signal over the
  covered portion of the interval, divided by the covered time. Exact for *any* spacing;
  for regularly-sampled grid-aligned data it equals the trapezoid-rule mean (interval
  endpoints carry half-weight — this coincides with the plain arithmetic mean for linear
  ramps, but is NOT the same as pandas' left-closed ``.resample().mean()``).

- ``'sum'`` (accumulations: rainfall) -> a right-closed interval sum. An interval with
  **no** reading is missing (absent from the output), never a fabricated ``0``, while a
  genuinely-reported ``0.0`` is kept. **Values must be per-slot totals** (each reading is
  the accumulation over its own reporting slot) — NOT since-last-report accumulations from
  a totalizing gauge; such feeds must be differenced upstream. Resampling accumulations to
  a cadence FINER than the native reporting interval is not meaningful, and the sum refuses
  to do it: a reading whose accumulation slot (the span it is credited with, below) has an
  output boundary strictly inside it holds rain that belongs partly to two or more output
  intervals, so **every interval its slot touches is absent** (the *straddle* rule). A 10-min
  gauge resampled to 5 min, or daily manual reads resampled to 1 h, therefore store nothing
  in the intervals they would misplace. Unrounded jitter straddles the same way, so a jittery feed
  must declare ``round_to``. The rule is unconditional: ``min_coverage=0`` does not lift it.
  **Its limit is the slot estimate.** A reading's slot is guessed from the local median spacing
  (15 segments), so the rule cannot see a coarse run too short to move the median: up to 7
  coarser readings inside a finer era, or a few at a series edge, are credited one fine slot and
  stored whole. Where losses push the median up, a reading after a lost slot is credited it, and
  an interval holding fewer slots than its coverage says is published. A source that knows its
  slot marks its left-out slots (``mark_missing_slots``), which fixes the second case; nothing in
  the stamps can fix the first, so a subhourly product watches each station's logging
  (``intervals.fit_report``).

- ``'point'`` (instantaneous samples published as-is) -> an **identity pass-through**: a
  reading exactly on the ``freq`` grid is kept with its value untouched, an off-grid reading
  is absent, and two readings on one stamp raise. No interval is estimated, so the
  missing-data rules below do not apply to it.

Missing data is handled by a two-rule pipeline — the two rules are anchored to two
different clocks and are NOT derivable from each other:

1. **The gap rule (``max_gap``) — the data's clock.** The estimator for the mean spans
   beyond the aggregation interval (the piecewise-linear model reaches from reading to
   reading regardless of interval boundaries) and must be told where to stop: consecutive
   observations farther apart than ``max_gap`` are a *hole* the signal is never
   interpolated across. By default the threshold adapts per segment as
   ``gap_multiplier x`` the **local median native interval** (a rolling window of
   ``_GAP_WINDOW`` segments), so a station that logged 30-min data twenty years ago and
   5-min data today gets the right threshold in each era (a global median would misjudge
   one era wholesale). ``max_gap`` may instead be given absolutely (same forms as
   ``freq``). Interpolation honesty is a property of the source's sampling design — never
   of the output frequency, which is why there is deliberately no coupling to ``freq``.

2. **The coverage rule (``min_coverage``) — the output's clock.** Once holes are excluded,
   each output interval is judged by how much of it is genuinely covered: below
   ``min_coverage`` (default **0.75**, in line with common climatological completeness
   practice) the interval is absent rather than summarized from too little data. For the
   mean, coverage is the non-hole time fraction; for the sum, each reading covers its
   accumulation slot (the span back to the previous reading, capped at **one local native
   interval** — a reading after skipped slots covers only its own slot, so a skipped slot is
   not credited as measured while the local median still reads the true slot), and an
   under-covered interval is absent rather than published as a silent undercount. The
   interval holding a series' **first** stamp (a reading or a marker) is never output:
   the data before it is unknown, and when the series is one fetch window the interval
   is cut by the window's start, so publishing it would overwrite a complete stored total
   with a partial one. Overlapping fetch windows cover each other's first interval. (A
   single-reading series is the same case: it contributes no coverage, kept only when
   ``min_coverage=0``.) Missingness in telemetry is not random —
   outages correlate with extreme events — so the default is deliberately conservative. Set
   ``min_coverage=0`` to disable. The threshold comparison is float-based; prefer
   binary-friendly fractions (0.75, 0.5) for exact behavior at the boundary.

``round_to`` declares the source's TRUE timestamp precision (e.g. ``'1min'`` for a station
whose feed stamps 10:59:59 / 11:00:01 for what is really an 11:00:00 reading). Timestamps
are rounded to the nearest multiple *before* binning — jittered boundary readings bin into
the correct interval, and two jittery renderings of the same reading collide and merge via
the duplicate collapse instead of double-counting. ``None`` (default) = no rounding.

Input/output contract:

- Time is handled in **microseconds** (``datetime64[us]``) — python ``datetime``'s native
  resolution, with a ±290,000-year range so realistic corrupt dates convert visibly instead
  of overflowing. Sub-microsecond input precision is truncated.
- ``times``: anything convertible to ``datetime64`` — ISO-format strings, ``datetime64``
  arrays of any unit, python ``datetime`` objects, or pandas DatetimeIndex/Series (tz-aware
  input is converted to UTC-naive). ``None``/``NaT`` entries are dropped. Timezone handling
  is otherwise the caller's job (pass UTC).
- ``values``: numeric array-like; ``None``/``NaN`` entries are dropped, non-numeric raises. The
  one exception is ``'sum'``, where a NaN is a **missing-slot marker** (0.9.0): it counts in the
  spacing, so the reading after it covers only its own slot, but it adds no value or coverage and
  makes no interval. A source that knows its slot inserts them with ``mark_missing_slots``;
  without them the sum judges a reading's slot by the local median spacing.
- Returns are plain ``(times, values)`` tuples: ascending ``datetime64[us]`` interval-start
  labels (envlib convention) + ``float64`` values. **Empty means ``times.size == 0``** —
  never test the pair itself with ``len()``/truthiness; unpack immediately
  (``t, v = resample(...)``).
- Both resamplers are **epoch-anchored** (labels are multiples of ``freq`` since
  1970-01-01), which differs from pandas' start-of-day anchoring only for frequencies that
  do not divide 24 h.
"""

from __future__ import annotations

import datetime
import re

import numpy as np

_MIN_MEAN_POINTS = 2  # need >= 2 observations to form one linear segment
_GAP_WINDOW = 15  # segments in the rolling local-median window of the adaptive gap rule
_UNIT_US = {
    'h': 3_600_000_000,
    'min': 60_000_000,
    's': 1_000_000,
    'D': 86_400_000_000,
}
_FREQ_RE = re.compile(r'^([1-9]\d*)?(h|min|s|D)$')


def _freq_us(freq) -> int:
    """A fixed positive interval -> integer microseconds.

    Accepts ``np.timedelta64`` (fixed units only — calendar M/Y raise), ``datetime.timedelta``,
    or a ``'<n><unit>'`` string with unit in {'h', 'min', 's', 'D'} (n defaults to 1, e.g.
    '1h', '15min', 'D'), plus the envlib CV code ``'day'`` (= '1D'). Anything else — including
    zero, negative, and NaT durations — raises ValueError; never silently mis-parses.
    """
    if isinstance(freq, np.timedelta64):
        if np.datetime_data(freq.dtype)[0] in ('M', 'Y'):
            msg = f'unrecognized freq {freq!r}: calendar units are not fixed durations'
            raise ValueError(msg)
        if np.isnat(freq):
            msg = f'unrecognized freq {freq!r}: NaT is not a duration'
            raise ValueError(msg)
        us = int(freq.astype('timedelta64[us]').astype('int64'))
    elif isinstance(freq, datetime.timedelta):
        us = freq // datetime.timedelta(microseconds=1)
    elif freq == 'day':  # the envlib frequency_interval CV code for daily
        us = _UNIT_US['D']
    else:
        m = _FREQ_RE.match(freq) if isinstance(freq, str) else None
        if m is None:
            msg = f"unrecognized freq {freq!r}: expected '<n><unit>', unit in ('h', 'min', 's', 'D'), e.g. '15min'"
            raise ValueError(msg)
        us = int(m.group(1) or 1) * _UNIT_US[m.group(2)]
    if us <= 0:
        msg = f'freq must be a positive duration, got {freq!r}'
        raise ValueError(msg)
    return us


def _to_dt64us(times) -> np.ndarray:
    """Convert to ``datetime64[us]`` (python datetime's native resolution).

    The ``[us]`` range is ±290k years, so overflow is a non-issue for realistic input;
    ``datetime64`` array casts raise OverflowError beyond it (ISO strings with absurd
    5+-digit years beyond that range are numpy-parsed and may still wrap — practical
    inputs are unaffected). Sub-microsecond precision in ``datetime64`` input is truncated.
    """
    a = np.asarray(times)
    if a.dtype.kind == 'M':
        return a.astype('datetime64[us]')
    return np.asarray(times, dtype='datetime64[us]')


def _empty() -> tuple[np.ndarray, np.ndarray]:
    return np.empty(0, dtype='datetime64[us]'), np.empty(0, dtype='float64')


def _prep(times, values, round_to=None, *, collapse=True, keep_nan=False) -> tuple[np.ndarray, np.ndarray]:
    """Drop NaT/NaN/±inf, round to the declared precision, sort, and collapse duplicate timestamps
    (by mean — rounding runs first, so jittery duplicates collide and merge). Returns int64-us t, float v.
    ``collapse=False`` leaves duplicates in place (sorted, stable) for the caller to judge.
    ``keep_nan=True`` keeps NaN values as missing-slot markers (the sum's): a stamp with both a
    marker and a reading keeps the reading, and a stamp holding only markers stays a marker."""
    dt = _to_dt64us(times)
    v = np.asarray(values, dtype='float64')
    ok = ~np.isnat(dt) & (~np.isinf(v) if keep_nan else np.isfinite(v))
    t = dt[ok].astype('int64')
    v = v[ok]
    if t.size == 0:
        return t, v
    if round_to is not None:
        r = _freq_us(round_to)
        t = ((t + r // 2) // r) * r  # round half up; floor-division-correct pre-1970 too
    order = np.argsort(t, kind='stable')
    t, v = t[order], v[order]
    if collapse and t.size > 1 and np.any(np.diff(t) == 0):
        ut, inv = np.unique(t, return_inverse=True)
        real = np.isfinite(v)
        n_real = np.bincount(inv, weights=real.astype('float64'))
        total = np.bincount(inv, weights=np.where(real, v, 0.0))
        with np.errstate(invalid='ignore', divide='ignore'):
            v = np.where(n_real > 0, total / n_real, np.nan)  # a marker never averages into a reading
        t = ut
    return t, v


def _local_medians(diffs: np.ndarray) -> np.ndarray:
    """Per-segment LOCAL median native interval (rolling window, edge-padded).

    The local (not global) median makes the adaptive gap rule survive within-station
    regime changes — a station that logged 30-min data for years and 5-min data since
    is judged by each era's own cadence. Falls back to the global median for series
    shorter than the window.
    """
    if diffs.size < _GAP_WINDOW:
        return np.full(diffs.shape, float(np.median(diffs))) if diffs.size else diffs.astype('float64')
    # edges use CENTERED SHRINKING windows (clipped to the real data). The two tempting
    # alternatives both fail a real case: edge-value padding replicates a leading/trailing
    # outage into its own window; a fixed nearest-full-window median swamps a short edge era
    # (< window/2 segments) with the neighboring regime. A centered clipped window keeps the
    # edge segment's own side in the majority in both cases.
    pad = _GAP_WINDOW // 2
    med = np.empty(diffs.shape, dtype='float64')
    interior = np.median(np.lib.stride_tricks.sliding_window_view(diffs, _GAP_WINDOW), axis=1)
    med[pad : pad + interior.size] = interior
    n = diffs.size
    for i in range(pad):
        med[i] = np.median(diffs[: i + pad + 1])
        med[n - 1 - i] = np.median(diffs[n - 1 - i - pad :])
    return med


def _local_minimums(diffs: np.ndarray) -> np.ndarray:
    """Per-segment local MINIMUM spacing, over the median's centered, edge-shrinking window. Used
    to tell a coarse era (no two readings one slot apart) from a gauge that only leaves slots out."""
    if diffs.size < _GAP_WINDOW:
        return np.full(diffs.shape, float(diffs.min())) if diffs.size else diffs.astype('float64')
    pad = _GAP_WINDOW // 2
    out = np.empty(diffs.shape, dtype='float64')
    out[pad : pad + diffs.size - 2 * pad] = np.lib.stride_tricks.sliding_window_view(diffs, _GAP_WINDOW).min(axis=1)
    n = diffs.size
    for i in range(pad):
        out[i] = diffs[: i + pad + 1].min()
        out[n - 1 - i] = diffs[n - 1 - i - pad :].min()
    return out


def _gap_thresholds(diffs: np.ndarray, max_gap, gap_multiplier: float) -> tuple[np.ndarray, np.ndarray]:
    """Per-segment (local median native interval, gap threshold) in us — no freq coupling."""
    med = _local_medians(diffs)
    if max_gap is not None:
        return med, np.full(diffs.shape, float(_freq_us(max_gap)))
    return med, med * gap_multiplier


def _resample_mean(
    times, values, *, freq='1h', max_gap=None, gap_multiplier=3.0, min_coverage=0.75, round_to=None
) -> tuple[np.ndarray, np.ndarray]:
    """Exact trapezoidal time-weighted mean of an instantaneous signal onto a fixed cadence.

    Returns ``(times, values)``: interval-start ``datetime64[us]`` labels + ``float64``
    values; holes are never interpolated across, and intervals covered below
    ``min_coverage`` are absent (see the module docstring for the two-rule pipeline).
    Empty means ``times.size == 0``. ``round_to``: the source's true timestamp precision.
    """
    freq_us = _freq_us(freq)
    t, v = _prep(times, values, round_to)
    if t.size < _MIN_MEAN_POINTS:
        return _empty()

    seg_dur = np.diff(t)  # (n-1,)
    _med, thr = _gap_thresholds(seg_dur, max_gap, gap_multiplier)
    seg_gap = seg_dur > thr

    # interval boundaries strictly inside (t0, t_last); these become cut points so no
    # sub-segment ever straddles a boundary (=> each sub-segment lies in exactly one interval).
    first_b = (t[0] // freq_us + 1) * freq_us
    last_b = (t[-1] // freq_us) * freq_us
    hb = np.arange(first_b, last_b + 1, freq_us, dtype='int64') if last_b >= first_b else np.empty(0, 'int64')
    if hb.size:
        si = np.clip(np.searchsorted(t, hb, side='right') - 1, 0, t.size - 2)
        frac = (hb - t[si]) / seg_dur[si]
        v_hb = v[si] + (v[si + 1] - v[si]) * frac
    else:
        v_hb = np.empty(0, 'float64')

    cut_t = np.concatenate([t, hb])
    cut_v = np.concatenate([v, v_hb])
    order = np.argsort(cut_t, kind='stable')
    cut_t, cut_v = cut_t[order], cut_v[order]

    a_t, b_t = cut_t[:-1], cut_t[1:]
    a_v, b_v = cut_v[:-1], cut_v[1:]
    dur = (b_t - a_t).astype('float64')
    # which original segment each sub-segment sits in (via its midpoint) -> gap status
    mid = a_t + (b_t - a_t) // 2
    sub_seg = np.clip(np.searchsorted(t, mid, side='right') - 1, 0, t.size - 2)
    covered = (~seg_gap[sub_seg]) & (dur > 0)
    if not covered.any():
        return _empty()

    area = (a_v + b_v) * 0.5 * dur  # trapezoidal integral of the linear sub-segment
    hour = a_t // freq_us  # sub-segment lies in one interval -> floor(left)

    hh = hour[covered]
    uh, inv = np.unique(hh, return_inverse=True)
    integ = np.bincount(inv, weights=area[covered])
    cov = np.bincount(inv, weights=dur[covered])
    val = integ / cov
    keep = cov >= min_coverage * freq_us
    return (uh[keep] * freq_us).astype('datetime64[us]'), val[keep]


def _resample_sum(
    times, values, *, freq='1h', max_gap=None, gap_multiplier=3.0, min_coverage=0.75, round_to=None
) -> tuple[np.ndarray, np.ndarray]:
    """Right-closed interval sum of an accumulation signal (interval-start labels).

    A reading is attributed to the interval it *closes* (a reading exactly on a boundary
    belongs to the interval ending there) — which is why ``round_to`` matters here: a
    boundary reading jittered to 11:00:01 would otherwise sum into the wrong hour.

    Coverage: each reading covers its accumulation slot — the span back to the previous
    reading, capped at ONE local native interval (values are per-slot totals: a reading
    after skipped slots covers only its own slot while the local median reads the true slot;
    see the module docstring). An interval covered below ``min_coverage`` is absent rather
    than published as a silent undercount (an hour holding 8 of its 12 five-minute slots is
    not an hourly total). The interval holding the first stamp is never output, whatever
    ``min_coverage`` is (its start is unknowable; a fetch window's first interval is cut by
    the window) — a single-reading series is the same case. An
    interval with no reading at all is absent — never a fabricated ``0`` — while a reported
    ``0.0`` counts as full coverage of its slot and is kept.

    Straddle: a reading whose slot ``(t - span, t]`` has an interval boundary strictly inside
    it holds rain belonging to more than one interval, so every interval the slot touches is
    absent, whatever its coverage and whatever ``min_coverage`` is (module docstring).

    Duplicate timestamps collapse **by mean** before summing (the web-service-retry
    failure mode: the same reading served twice must not double-count); with ``round_to``,
    jittery near-duplicates collide onto the same timestamp first and merge the same way.
    Bins are epoch-anchored (see the module docstring).
    """
    freq_us = _freq_us(freq)
    t, v = _prep(times, values, round_to, keep_nan=True)
    if not np.isfinite(v).any():
        return _empty()
    ul, sums, cov, tainted = _sum_parts(t, v, freq_us, max_gap, gap_multiplier)
    keep = (cov >= min_coverage * freq_us) & (ul != _first_label(t, freq_us))
    if tainted.size:
        keep &= ~np.isin(ul, tainted)
    return ul[keep].astype('datetime64[us]'), sums[keep]


def _first_label(t, freq_us: int) -> int:
    """The interval holding a series' first stamp (a reading or a marker), which is never output:
    the data before that stamp is unknown, and when the series is one fetch window the interval is
    cut by the window's start. Unconditional — ``min_coverage=0`` does not lift it."""
    return int(((t[0] - 1) // freq_us) * freq_us)


def _sum_parts(t, v, freq_us: int, max_gap, gap_multiplier: float):
    """The sum engine before the keep decision, on prepared (sorted, unique) int64-us stamps:
    interval labels, their sums, their coverage in us, and the straddled labels. Shared with
    ``intervals``, so the assessment measures exactly what a build stores.

    A NaN value is a missing-slot marker: it counts in the spacing (so the next reading's slot
    starts at it) but adds no value, no coverage and no straddle, and makes no interval itself."""
    lab = ((t - 1) // freq_us) * freq_us  # right-closed, left-labeled
    real = np.isfinite(v)

    tainted = np.empty(0, dtype='int64')
    if t.size == 1:
        spans = np.array([0.0])
    else:
        diffs = np.diff(t)
        med, _thr = _gap_thresholds(diffs, max_gap, gap_multiplier)
        d = diffs.astype('float64')
        # each reading covers AT MOST one local native slot: crediting the full gap back
        # would count skipped slots as measured (an hour missing every third rain slot
        # would publish as complete). min(d, med) also caps post-hole readings for free.
        s = np.minimum(d, med)
        # the FIRST reading's slot is unknowable, and in a fetch window its interval is cut
        # by the window start: it credits nothing (and its interval is zeroed below)
        spans = np.concatenate([[0.0], s])
        r = real[1:]
        tainted = _straddled_labels(t[1:][r], lab[1:][r], s[r], freq_us)

    ul, inv = np.unique(lab[real], return_inverse=True)
    sums = np.bincount(inv, weights=v[real])
    cov = np.minimum(np.bincount(inv, weights=spans[real]), float(freq_us))
    return ul, sums, cov, tainted


def _straddling_stamps(t, v, freq_us: int, max_gap, gap_multiplier: float) -> np.ndarray:
    """The stamps of the readings whose credited slot straddles an interval boundary, on prepared
    stamps (markers included). Used to keep a marker from vouching for such a reading."""
    if t.size < 2:  # noqa: PLR2004 - a slot needs a previous stamp
        return np.empty(0, dtype='int64')
    diffs = np.diff(t)
    med, _thr = _gap_thresholds(diffs, max_gap, gap_multiplier)
    s = np.minimum(diffs.astype('float64'), med)
    lab = ((t[1:] - 1) // freq_us) * freq_us
    hit = (lab.astype('float64') > t[1:].astype('float64') - s) & np.isfinite(v[1:])
    return t[1:][hit]


def _straddled_labels(t, lab, span, freq_us: int) -> np.ndarray:
    """Labels of every interval touched by a reading whose slot ``(t - span, t]`` has an
    interval boundary strictly inside it (the straddle rule, module docstring).

    ``t``/``lab``: int64 us stamps and their right-closed labels; ``span``: each reading's
    credited slot length in us (float — a local median can be fractional). A reading's slot
    starts at ``t - span``; a boundary lies strictly inside it exactly when its own label is
    later than that start.
    """
    start = t.astype('float64') - span
    hit = lab.astype('float64') > start
    if not hit.any():
        return np.empty(0, dtype='int64')
    first = np.floor(start[hit] / freq_us).astype('int64') * freq_us  # interval holding the slot start
    last = lab[hit]
    n = (last - first) // freq_us + 1
    offsets = np.arange(int(n.sum()), dtype='int64') - np.repeat(np.cumsum(n) - n, n)
    return np.unique(np.repeat(first, n) + offsets * freq_us)


def _alive_coverage(t, freq_us: int, gap_us: int) -> tuple[np.ndarray, np.ndarray]:
    """Alive time per interval for an event logger: the segments between consecutive stamps no more than
    ``gap_us`` apart, cut at the interval boundaries. Returns (interval labels, alive time in us), only for
    intervals with alive time. Its own function, so the mean engine is never touched by the event sum."""
    if t.size < 2:  # noqa: PLR2004 - a segment needs two stamps
        return np.empty(0, 'int64'), np.empty(0, 'float64')
    a, b = t[:-1], t[1:]
    ok = (b - a) <= gap_us
    a, b = a[ok], b[ok]
    if a.size == 0:
        return np.empty(0, 'int64'), np.empty(0, 'float64')
    first = (a // freq_us) * freq_us  # the interval holding the segment's start
    last = ((b - 1) // freq_us) * freq_us  # the interval holding its last instant (an end at L + f stays out of L + f)
    n = (last - first) // freq_us + 1
    lab = np.repeat(first, n) + (np.arange(int(n.sum())) - np.repeat(np.cumsum(n) - n, n)) * freq_us
    lo = np.maximum(np.repeat(a, n), lab)
    hi = np.minimum(np.repeat(b, n), lab + freq_us)
    ul, inv = np.unique(lab, return_inverse=True)
    return ul, np.bincount(inv, weights=(hi - lo).astype('float64'))


def _resample_events(
    times, values, *, freq='1h', max_gap=None, gap_multiplier=3.0, min_coverage=0.75, round_to=None
) -> tuple[np.ndarray, np.ndarray]:
    """Right-closed interval sum of an EVENT logger: a tipping bucket that logs each tip as it happens, with a
    0 reading (a heartbeat) at a fixed interval while it runs.

    The total of ``(L, L + freq]`` is every reading in it, zeros included. There is no slot: a tip is an
    instant, so no reading straddles a boundary, and none is marked. Whether an interval is known is judged
    by the logger's liveness instead of by slots: consecutive readings (tips or heartbeats) no more than
    ``max_gap`` apart make the time between them alive, and an interval alive for at least ``min_coverage``
    of its length is output, as ``0.0`` when it holds no reading. A silence longer than ``max_gap`` is an
    outage, never a dry spell. The interval holding the first stamp is never output (its start is unknown),
    as for the slot sum. ``max_gap`` is required (it is the source's heartbeat tolerance, decided in config);
    ``gap_multiplier`` is unused, because a local median of event spacing shrinks in a storm. A NaN
    (a slot logger's missing-slot marker) refuses.

    Readings on one stamp merge by their maximum (a mean would halve a tip that shares its stamp with a
    heartbeat). Through the Hilltop adapter they never arrive: ``hilltop._dedupe`` drops an exact repeat, and both
    readings of a stamp served with two values, so a tip on a heartbeat's stamp is lost there (README, limits).

    A positive reading that ends a silence longer than ``max_gap`` makes its interval missing (0.13.0): it may be
    a council-made total for the silence, which no stamp can place.

    Limits: a dead stretch up to ``max_gap`` reads dry; a logger without heartbeats loses its dry hours and
    the wet hours next to its silences; a tip delivered after the heartbeat that follows it reads low until
    a later fetch includes it; a council-made total after a silence no longer than ``max_gap``, or written among
    live heartbeats, is summed where its stamp falls."""
    del gap_multiplier  # the event sum's gap is absolute
    if max_gap is None:
        msg = 'the event sum needs max_gap (the longest silence that is still a live logger)'
        raise ValueError(msg)
    freq_us, gap_us = _freq_us(freq), _freq_us(max_gap)
    t, v = _prep(times, values, round_to, collapse=False, keep_nan=True)
    if np.isnan(v).any():
        msg = 'the event sum takes no missing-slot markers (NaN): they belong to slot logging'
        raise ValueError(msg)
    if t.size == 0:
        return _empty()
    if t.size > 1 and np.any(np.diff(t) == 0):
        # one stamp served twice: a repeated tip counts once, and a tip beside a heartbeat keeps its depth (a
        # mean would halve it); two real tips in one stamp are not told apart
        t, inv = np.unique(t, return_inverse=True)
        mx = np.full(t.size, -np.inf)
        np.maximum.at(mx, inv, v)
        v = mx
    lab = ((t - 1) // freq_us) * freq_us  # right-closed, left-labeled
    ul, inv = np.unique(lab, return_inverse=True)
    sums = np.bincount(inv, weights=v)
    cl, cov = _alive_coverage(t, freq_us, gap_us)
    keep = (cov >= min_coverage * freq_us) & (cl != _first_label(t, freq_us))
    # a positive reading that ends a silence longer than max_gap cannot be placed: it may be a council's total for
    # the silence (MDC's code-300 stretches), and stamped just after a boundary it would sit whole in an interval the
    # live readings after it make known (review wcrc-names-plan-1, finding 2). Its interval is missing.
    ends_dead = np.concatenate(([False], np.diff(t) > gap_us)) & (v > 0)
    if ends_dead.any():
        keep &= ~np.isin(cl, lab[ends_dead])
    cl = cl[keep]
    pos = np.clip(np.searchsorted(ul, cl), 0, ul.size - 1)
    vals = np.where(ul[pos] == cl, sums[pos], 0.0)
    return cl.astype('datetime64[us]'), vals


def _resample_point(
    times,
    values,
    *,
    freq='1h',
    max_gap=None,  # noqa: ARG001 - accepted for API symmetry; a point has no gaps to bridge
    gap_multiplier=3.0,  # noqa: ARG001 - as above
    min_coverage=0.75,  # noqa: ARG001 - as above; no interval is estimated
    round_to=None,
) -> tuple[np.ndarray, np.ndarray]:
    """Identity pass-through of instantaneous samples at their native cadence.

    No estimation of any kind: after rounding to ``round_to``, a reading is kept only if it
    lies exactly on the epoch-anchored ``freq`` grid, with its value untouched; off-grid
    readings are absent (a point dataset never interpolates to an instant it did not
    observe). Two readings on one stamp raise rather than merge — averaging them would
    publish a value nobody measured, so the producer must dedupe upstream. A producer that
    wants jittered stamps snapped onto the grid declares ``round_to=freq``. ``max_gap``,
    ``gap_multiplier`` and ``min_coverage`` are accepted for API symmetry and unused (there
    are no intervals to cover).
    """
    freq_us = _freq_us(freq)
    t, v = _prep(times, values, round_to, collapse=False)
    if t.size == 0:
        return _empty()
    dup = np.flatnonzero(np.diff(t) == 0)
    if dup.size:
        first = t[dup[0]].astype('datetime64[us]')
        msg = (
            f"statistic='point': {dup.size} duplicate timestamp(s) after round_to (first at {first}); "
            'a point dataset never merges readings — dedupe upstream'
        )
        raise ValueError(msg)
    on_grid = (t % freq_us) == 0  # np.remainder takes the divisor's sign, so pre-1970 stamps work too
    return t[on_grid].astype('datetime64[us]'), v[on_grid]


def mark_missing_slots(
    times, values, slot, *, start=None, round_to=None, protect=None
) -> tuple[np.ndarray, np.ndarray]:
    """Insert a NaN reading at the end of every ``slot`` (epoch-anchored, right-closed) that holds
    no reading, for a per-slot-total source that KNOWS its slot. A slot holding any reading is
    present, so a total stamped 10:59 for the hour ending 11:00 leaves that hour unmarked.

    For ``resample(statistic='sum')`` a NaN is a missing-slot marker: the reading after it covers
    only its own slot, which the resampler cannot tell from a coarser slot by the stamps alone (an
    hourly gauge that left out an hour looks 2-hourly there). **A marker is the source vouching for
    its slot: it switches the straddle rule off for the reading after it**, so a reading whose true
    slot is longer than ``slot`` would be stored whole in one interval. Three guards:

    - ``round_to`` (the same value passed to ``resample``): slots are judged on rounded stamps, and
      no marker is placed immediately before a reading that is off the ``slot`` grid after rounding
      (a late or drifting stamp), so the resampler judges that reading by its own spacing.
    - ``protect``: stamps (as rounded by ``round_to``) of readings no marker may vouch for
      (``intervals.subhourly_series`` passes the readings that straddle in the unmarked series,
      i.e. readings coarser than ``slot``).
    - ``start``: the earliest instant the series is known to cover (a fetch window's start,
      estimated so it is never earlier than the true one). Slots are marked from the first slot
      boundary at or after it, so the first reading after a long dry spell or an outage inside the
      window has a marker before it and its interval is kept. Without ``start``, marking begins at
      the first reading.

    Without markers the sum judges each reading's slot by the local median spacing; see the module
    docstring for what that can and cannot see. Returns ``(times, values)`` in ``datetime64[us]`` /
    ``float64``, sorted; readings keep their own stamps.
    """
    slot_us = _freq_us(slot)
    t = _to_dt64us(times).astype('int64')
    v = np.asarray(values, dtype='float64')
    if t.size == 0:
        return t.astype('datetime64[us]'), v
    r = t
    if round_to is not None:
        rr = _freq_us(round_to)
        r = ((t + rr // 2) // rr) * rr
    order = np.argsort(r, kind='stable')
    t, v, r = t[order], v[order], r[order]
    lo = int(r[0]) if start is None else min(int(_to_dt64us([start]).astype('int64')[0]), int(r[0]))
    hi = int(r[-1])
    grid = np.arange(-(-lo // slot_us) * slot_us, (hi // slot_us) * slot_us + 1, slot_us, dtype='int64')
    present = ((r - 1) // slot_us) * slot_us + slot_us  # the end of the slot each reading closes
    missing = grid[~np.isin(grid, present)]
    if missing.size:
        # readings no marker may vouch for: off the slot grid after rounding, or protected
        guarded = r % slot_us != 0
        if protect is not None:
            guarded |= np.isin(r, _to_dt64us(protect).astype('int64'))
        nxt = np.searchsorted(r, missing, side='right')  # the first reading after each marker
        # every marker back to the reading before: a single surviving marker would still vouch
        # (round hilltop-code-2: a 15-min total kept the marker 10 min before it)
        drop = (nxt < r.size) & guarded[np.minimum(nxt, r.size - 1)]
        missing = missing[~drop]
    tt = np.concatenate([t, missing])
    vv = np.concatenate([v, np.full(missing.size, np.nan)])
    o = np.argsort(tt, kind='stable')
    return tt[o].astype('datetime64[us]'), vv[o]


_STATISTICS = {'mean': _resample_mean, 'sum': _resample_sum, 'point': _resample_point}


def resample(
    times,
    values,
    *,
    statistic='mean',
    freq='1h',
    max_gap=None,
    gap_multiplier=3.0,
    min_coverage=0.75,
    round_to=None,
    events=False,
) -> tuple[np.ndarray, np.ndarray]:
    """Resample one station's raw telemetry to a fixed cadence.

    ``statistic`` selects both the aggregation and the signal model behind it — pass the
    dataset's envlib ``aggregation_statistic`` metadata value, so the declared identity and
    the computation can never drift:

    - ``'mean'`` — instantaneous signals (river stage, flow): the exact trapezoidal
      time-weighted mean of the piecewise-linear signal.
    - ``'sum'`` — accumulations (rainfall): the right-closed per-slot-total sum.
    - ``'point'`` — instantaneous samples published at their native cadence: on-grid
      readings pass through untouched, off-grid readings are absent, duplicates raise.

    Future statistics of the instantaneous signal (median/min/max share its whole segment
    machinery, differing only in the final reduction) will slot in here without an API
    change. The two-rule missing-data pipeline (module docstring) applies to ``'mean'``
    and ``'sum'``; ``'point'`` estimates nothing, so it has none. Returns the standard
    ``(times, values)`` tuple.

    ``events=True`` (with ``statistic='sum'`` and a required ``max_gap``) sums an event logger, a tipping
    bucket that logs each tip with heartbeat zeros between, instead of per-slot totals (``_resample_events``).
    It is a property of the source, not of the product: the dataset is still a sum.
    """
    try:
        fn = _STATISTICS[statistic]
    except (KeyError, TypeError) as e:
        msg = f'unsupported statistic {statistic!r}: supported {tuple(_STATISTICS)}'
        raise ValueError(msg) from e
    if events:
        if statistic != 'sum':
            msg = f'events=True is a sum of event-logged readings; statistic {statistic!r} cannot take it'
            raise ValueError(msg)
        fn = _resample_events
    return fn(
        times,
        values,
        freq=freq,
        max_gap=max_gap,
        gap_multiplier=gap_multiplier,
        min_coverage=min_coverage,
        round_to=round_to,
    )
