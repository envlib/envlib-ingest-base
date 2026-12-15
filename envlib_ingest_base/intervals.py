"""Evidence for a station's logging interval, measured by the resampler itself.

A subhourly product has one interval for all its stations (``frequency_interval`` is hashed into
the dataset id), and each station joins it from a start a human decides. This module supplies
the evidence for both decisions, and nothing here decides anything at run time.

The measure is **what the real resampler stores**. For each calendar month (UTC), ``monthly_fit``
counts the intervals the station's covered time could fill and the intervals
``resample(statistic=..., freq=...)`` actually outputs. A station whose logging fits the
interval stores nearly all of them. A station that does not fit stores few, because the sum's
straddle rule refuses intervals its readings would misplace, and a point product keeps only
on-grid readings. Because the measure calls the production code path, there is no second
definition of "fits" to drift from the first.

``propose_start`` turns the months into a proposed start for the assessment; plan 2 records the
confirmed start in config. ``fit_report`` gives the same measure for one fetch window, for a
caller that wants to raise an alarm. ``subhourly_series`` cuts a series at its configured start.

Statistics: ``'point'`` (subhourly flow and stage) and ``'sum'`` (subhourly rain). Holes are
judged by the resampler's own gap rule (``gap_multiplier`` x the local median interval), so an
outage is neutral rather than a misfit: its time is not "covered", so its intervals are not
expected.
"""

from __future__ import annotations

import numpy as np

from envlib_ingest_base.resample import (
    _first_label,
    _freq_us,
    _gap_thresholds,
    _local_minimums,
    _prep,
    _straddling_stamps,
    _sum_parts,
    mark_missing_slots,
    resample,
)

_STATISTICS = ('point', 'sum')
_MONTH = 'datetime64[M]'
_DAY_US = 86_400_000_000
EVENT_SHARE_FLAG = 0.5  # above this share of off-spacing wet readings, a gauge logs events (tips), not slot totals


def _check_statistic(statistic, allowed=_STATISTICS) -> None:
    if statistic not in allowed:
        msg = f'statistic must be one of {allowed} (the subhourly products), got {statistic!r}'
        raise ValueError(msg)


def mean_fit(times, freq) -> tuple:
    """THE fit rule for a time-weighted mean (Mike, 2026-12-08): the logging fits ``freq`` when its modal interval
    is at or finer than ``freq``. Missed readings and off-grid stamps cost nothing (the mean's gap and coverage
    rules handle them); only logging coarser than the interval does, because then most values would be drawn
    between readings. Returns ``(fits, modal_s)``, ``(None, None)`` with fewer than 2 readings. Used by the
    runner's alarm and by ``monthly_fit``, so the two cannot drift."""
    t, _v = _prep(times, np.zeros(len(np.asarray(times))), None)
    modal = _modal_diff(t)
    if modal is None:
        return None, None
    return bool(modal <= _freq_us(freq)), modal / 1e6


def event_share(times, values, *, tolerance_s=1.0):
    """How event-like a rain record is: the share of wet readings whose spacing from the previous reading is not a
    whole multiple of the record's modal spacing (within ``tolerance_s``). A tipping bucket that logs each tip at an
    arbitrary second between regular heartbeats scores near 1; a gauge reporting per-slot totals scores 0, whatever
    its clock offset (the spacing, unlike the phase, does not move with the clock). None without a wet reading after
    the first, or with fewer than 2 readings: a dry sample cannot be judged. Flag above ``EVENT_SHARE_FLAG``."""
    t, v = _prep(times, values, None)
    if t.size < 2:  # noqa: PLR2004 - a spacing needs two readings
        return None
    wet = v[1:] > 0
    if not wet.any():
        return None
    modal = _modal_diff(t)
    r = np.diff(t)[wet] % modal
    return float((np.minimum(r, modal - r) > tolerance_s * 1e6).mean())


def _daily_modals(t) -> tuple[np.ndarray, np.ndarray]:
    """Each UTC day's modal spacing (int64 us) over sorted unique stamps: the modal of the spacings that END in the
    day (from each reading back to the one before it, across midnight too), for every day holding a reading after the
    first: ``(day numbers, modal spacings)``. A day with one reading is judged by its spacing from the previous
    reading, so a station logging once a day or less fits no subhourly interval (code review mdc-gaps-code-1,
    finding 1); only a day with no reading is neutral. A tie goes to the smallest spacing, as ``_modal_diff`` breaks
    it. Vectorized because a decades-long record has ~18,000 days."""
    if t.size < 2:  # noqa: PLR2004 - a spacing needs two readings
        return np.empty(0, 'int64'), np.empty(0, 'int64')
    d, day = np.diff(t), t[1:] // _DAY_US
    pairs, counts = np.unique(np.stack([day, d]), axis=1, return_counts=True)
    order = np.lexsort((pairs[1], -counts, pairs[0]))  # by day, then most common, then smallest
    pdays, pd_ = pairs[0][order], pairs[1][order]
    first = np.concatenate([[True], pdays[1:] != pdays[:-1]])
    return pdays[first], pd_[first]


def _mean_month(t, daily, freq, lo, hi) -> dict:
    """``monthly_fit``'s row for a mean: the month graded by its days, each judged by the mean's fit rule on the
    spacings that end in it (``daily = _daily_modals(t)``). A day with no reading is neutral (an outage). A stray
    reading after an outage is judged by its long spacing and is a misfit, so a month of stray readings ends a run in
    ``propose_start``: the cautious direction (Mike, 2026-12-08), because a station judged by too little would be
    published at an interval its logging cannot fill. ``expected`` = days judged, ``stored`` = days that fit."""
    rt = t[(t >= lo) & (t < hi)]
    days, modals = daily
    sel = (days >= lo // _DAY_US) & (days < -(-hi // _DAY_US))
    judged = int(sel.sum())
    fit = int((modals[sel] <= _freq_us(freq)).sum())
    modal = _modal_diff(rt)
    return {
        'n': int(rt.size),
        'modal_interval_s': None if modal is None else modal / 1e6,
        'on_grid_frac': float(np.mean(rt % modal == 0)) if modal else None,
        'expected': judged,
        'stored': fit,
        'straddled': None,
        'stored_frac': (fit / judged) if judged else None,
    }


def _modal_diff(t: np.ndarray):
    """The most common gap between readings (int64 us), or None with fewer than 2 readings."""
    if t.size < 2:  # noqa: PLR2004 - a gap needs two readings
        return None
    d, counts = np.unique(np.diff(t), return_counts=True)
    return int(d[np.argmax(counts)])


def _covered_runs(t: np.ndarray, gap_multiplier: float, max_gap) -> tuple[np.ndarray, np.ndarray]:
    """Covered time as maximal runs of consecutive non-hole segments, by the resampler's gap
    rule: (run starts, run ends) in int64 us."""
    if t.size < 2:  # noqa: PLR2004 - a segment needs two readings
        return np.empty(0, 'int64'), np.empty(0, 'int64')
    diffs = np.diff(t)
    _med, thr = _gap_thresholds(diffs, max_gap, gap_multiplier)
    ok = np.concatenate([[False], diffs <= thr, [False]])
    edges = np.flatnonzero(np.diff(ok.astype('int8')))
    first_seg, past_seg = edges[0::2], edges[1::2]  # run k covers segments [first_seg, past_seg)
    return t[first_seg], t[past_seg]


def _expected(starts, ends, freq_us: int, lo: int, hi: int) -> int:
    """How many grid instants the covered runs hold inside ``[lo, hi)`` (a point product; a sum's
    expected count comes from the coverage rule itself, in ``_measure``)."""
    if starts.size == 0:
        return 0
    first = -(-starts // freq_us) * freq_us  # first grid instant >= run start
    last = (ends // freq_us) * freq_us  # last grid instant <= run end
    first = np.maximum(first, -(-lo // freq_us) * freq_us)
    last = np.minimum(last, ((hi - 1) // freq_us) * freq_us)
    return int(np.where(last >= first, (last - first) // freq_us + 1, 0).sum())


def _build_input(t, v, statistic, freq_us, *, slot, round_to, gap_multiplier, max_gap, start=None):
    """The series exactly as a subhourly build feeds it to ``resample``: for a sum with a known
    ``slot``, left-out slots are marked, except before a reading no marker may vouch for: one off
    the slot grid, one that straddles in the unmarked series, or one in a stretch whose shortest
    local spacing exceeds ``slot`` (a coarse era never has two readings one slot apart, while a
    gauge that only leaves slots out does whenever it reports in a row). Shared by
    ``subhourly_series`` and the measures, so they cannot disagree."""
    if statistic != 'sum' or slot is None or t.size == 0:
        return t, v
    pt, pv = _prep(t, v, round_to, keep_nan=True)
    protect = _straddling_stamps(pt, pv, freq_us, max_gap, gap_multiplier)
    rt = pt[np.isfinite(pv)]
    if rt.size > 1:
        lm = _local_minimums(np.diff(rt))  # segment i ends at reading i + 1
        protect = np.union1d(protect, rt[np.r_[lm[0], lm] > _freq_us(slot)])
    return mark_missing_slots(t, v, slot, start=start, round_to=round_to, protect=protect.astype('datetime64[us]'))


def _measure(t, v, statistic, freq_us, lo, hi, *, gap_multiplier, max_gap, min_coverage, round_to) -> dict:
    """The fit measure over ``[lo, hi)``. ``t``/``v`` (as the build feeds them) may hold one reading
    past ``hi``, which closes the last interval and lets a slot straddling ``hi`` be judged.

    ``stored`` is what ``resample`` outputs in the range. ``expected`` is, for a point product, the
    grid instants inside covered time (holes by the gap rule excluded); for a sum, the intervals
    the coverage rule would keep if no reading straddled (so left-out slots are not counted as a
    misfit, only readings that do not fit the interval are)."""
    kw = {'max_gap': max_gap, 'gap_multiplier': gap_multiplier}
    pt, pv = _prep(t, v, round_to, keep_nan=(statistic == 'sum'))
    real = np.isfinite(pv)
    rt = pt[real]
    inside = (rt >= lo) & (rt < hi)
    n = int(inside.sum())
    modal = _modal_diff(rt[inside])
    on_grid = float(np.mean(rt[inside] % modal == 0)) if modal else None
    st, _sv = resample(pt.astype('datetime64[us]'), pv, statistic=statistic, freq=np.timedelta64(freq_us, 'us'),
                       min_coverage=min_coverage, **kw)  # fmt: skip
    st = st.astype('int64')
    stored = int(((st >= lo) & (st < hi)).sum())
    straddled = None
    if statistic == 'sum':
        if real.any():
            ul, _sums, cov, tainted = _sum_parts(pt, pv, freq_us, max_gap, gap_multiplier)
            in_range = (ul >= lo) & (ul < hi) & (ul != _first_label(pt, freq_us))
            expected = int((in_range & (cov >= min_coverage * freq_us)).sum())
            straddled = int(((tainted >= lo) & (tainted < hi)).sum())
        else:
            expected, straddled = 0, 0
    else:
        starts, ends = _covered_runs(rt, gap_multiplier, max_gap)
        expected = _expected(starts, ends, freq_us, lo, hi)
    return {
        'n': n,
        'modal_interval_s': None if modal is None else modal / 1e6,
        'on_grid_frac': on_grid,
        'expected': expected,
        'stored': stored,
        'straddled': straddled,
        'stored_frac': (stored / expected) if expected else None,
    }


def _prepared(times, values, statistic, round_to):
    """Sorted, rounded int64-us stamps and float values as the resampler prepares them (a sum keeps
    NaN missing-slot markers), plus the stamps that were served more than once before collapsing (a
    point build raises on those), one entry per extra copy."""
    dt = np.asarray(times).astype('datetime64[us]')
    raw, _ = _prep(dt, np.zeros(dt.size), round_to, collapse=False)
    dups = raw[1:][np.diff(raw) == 0] if raw.size > 1 else raw[:0]
    t, v = _prep(dt, values, round_to, keep_nan=(statistic == 'sum'))
    return t, v, dups


def monthly_fit(times, values, *, statistic, freq, slot=None, gap_multiplier=3.0, max_gap=None, min_coverage=0.75,
                round_to=None) -> list:  # fmt: skip
    """Per calendar month (UTC), how much of the station's record the real resampler stores at
    ``freq``, with the series fed exactly as a subhourly build feeds it (``slot``: the station's
    logging interval, for a sum; see ``subhourly_series``). Returns one dict per month that holds
    readings:

    ``month`` ('YYYY-MM'), ``n`` (readings), ``modal_interval_s``, ``on_grid_frac`` (share of
    readings on the epoch grid of the modal interval; low under clock drift), ``expected``,
    ``stored`` (outputs the resampler emits), ``straddled`` (sum only: intervals refused by the
    straddle rule), ``duplicates`` (stamps served twice; a point build raises on them) and
    ``stored_frac`` (``stored / expected``, None when nothing is expected). For a point product
    ``expected`` counts the grid instants inside covered time; for a sum, the intervals the
    coverage rule would keep if no reading straddled, so left-out slots lower neither count and
    only readings that do not fit the interval lower the share.

    The series is measured one month at a time (plus the first reading after it). ``stored_frac``
    is a share to compare with a threshold, not an exact count: the month's first interval is
    the series' first and is never output.

    ``statistic='mean'`` (0.12.0) applies the mean's one fit rule (``mean_fit``) day by day instead: ``expected``
    is the days holding a reading (each judged by the spacings ending in it), ``stored`` the days whose logging is at
    or finer than ``freq``, and
    ``stored_frac`` their share (``_mean_month``); ``slot`` and the gap arguments do not apply.
    """
    _check_statistic(statistic, (*_STATISTICS, 'mean'))
    freq_us = _freq_us(freq)
    t, v, dups = _prepared(times, values, 'point' if statistic == 'mean' else statistic, round_to)
    if t.size == 0:
        return []
    kw = {'gap_multiplier': gap_multiplier, 'max_gap': max_gap}
    months = np.unique(t.astype('datetime64[us]').astype(_MONTH))
    daily = _daily_modals(t) if statistic == 'mean' else None
    out = []
    for m in months:
        lo = int(m.astype('datetime64[us]').astype('int64'))
        hi = int((m + np.timedelta64(1, 'M')).astype('datetime64[us]').astype('int64'))
        if statistic == 'mean':
            row = _mean_month(t, daily, freq, lo, hi)
            row['duplicates'] = int(np.searchsorted(dups, hi) - np.searchsorted(dups, lo))
            row['month'] = str(m)
            out.append(row)
            continue
        i0 = int(np.searchsorted(t, lo, side='left'))
        # one reading past the month too: it closes the month's last interval, and a reading
        # straddling the month's end is judged
        i1 = min(int(np.searchsorted(t, hi, side='left')) + 1, t.size)
        ct, cv = _build_input(t[i0:i1].astype('datetime64[us]'), v[i0:i1], statistic, freq_us, slot=slot,
                              round_to=None, **kw)  # fmt: skip
        row = _measure(ct, cv, statistic, freq_us, lo, hi, min_coverage=min_coverage, round_to=None, **kw)
        row['duplicates'] = int(np.searchsorted(dups, hi) - np.searchsorted(dups, lo))
        row['month'] = str(m)
        out.append(row)
    return out


def propose_start(monthly: list, *, threshold: float = 0.9, floor: float = 0.5):
    """The start (first day of a month, as ``datetime64[D]``) of the trailing run of months
    whose ``stored_frac`` reaches ``threshold``, or None if the latest judged month does not.

    Months with nothing expected (outages) are neutral. One month at or above ``floor`` but
    below ``threshold`` is tolerated inside the run (a comms patch); a second one in a row, or
    any month below ``floor``, ends it. A human confirms every start, so the month resolution
    and the tolerance cost a review line, not data.
    """
    start = None
    weak = False  # a tolerated weak month sits between `start` and the months still to be read
    for row in reversed(monthly):
        frac = row['stored_frac']
        if frac is None:
            continue  # nothing expected (an outage): neutral
        if frac >= threshold:
            start, weak = row['month'], False
            continue
        if start is not None and frac >= floor and not weak:
            weak = True  # tolerated once; the start moves past it only if an earlier strong month follows
            continue
        break
    return None if start is None else np.datetime64(start, 'D')


def current_interval(times, *, days: int = 30):
    """The modal gap between readings over the last ``days`` before the last reading, in
    seconds (None with fewer than 2 readings there)."""
    t, _v = _prep(times, np.zeros(len(np.asarray(times))), None)
    if t.size == 0:
        return None
    t = t[t >= t[-1] - days * 86_400_000_000]
    modal = _modal_diff(t)
    return None if modal is None else modal / 1e6


def fit_report(times, values, *, statistic, freq, slot=None, gap_multiplier=3.0, max_gap=None, min_coverage=0.75,
               round_to=None, window_start=None) -> dict:  # fmt: skip
    """The fit measure over one fetch window, with the series fed as ``subhourly_series`` feeds it
    (same keys as a ``monthly_fit`` row, without ``month``). With fewer than 2 readings every
    measure is None: too little to judge, which is not the same as a misfit. For an update run,
    a ``straddled`` count above zero or a fall in ``stored_frac`` is the signal that a station's
    logging changed."""
    _check_statistic(statistic)
    freq_us = _freq_us(freq)
    t, v, dups = _prepared(times, values, statistic, round_to)
    n_dup = int(dups.size)
    if np.isfinite(v).sum() < 2:  # noqa: PLR2004
        return {'n': int(np.isfinite(v).sum()), 'modal_interval_s': None, 'on_grid_frac': None, 'expected': None,
                'stored': None, 'straddled': None, 'duplicates': n_dup, 'stored_frac': None}  # fmt: skip
    kw = {'gap_multiplier': gap_multiplier, 'max_gap': max_gap}
    ct, cv = _build_input(t.astype('datetime64[us]'), v, statistic, freq_us, slot=slot, round_to=None,
                          start=window_start, **kw)  # fmt: skip
    lo = int(t[0])
    if window_start is not None:  # the window covers from its start, so the measure does too
        lo = min(lo, int(np.datetime64(window_start, 'us').astype('int64')))
    row = _measure(ct, cv, statistic, freq_us, lo, int(t[-1]) + 1, min_coverage=min_coverage, round_to=None, **kw)
    row['duplicates'] = n_dup
    return row


def event_fit(times, values, *, freq, max_gap, live_gap, monthly=False):
    """THE fit rule for an event logger's subhourly sum (0.13.0): of the ``freq`` intervals the event sum keeps when
    liveness is judged at ``live_gap`` (the series' own ``max_gap``: the logger is running), the share it keeps at
    ``max_gap`` (the subhourly dataset's, no longer than ``freq``). A gauge whose heartbeat is finer than the interval
    keeps nearly all; one with an hourly heartbeat keeps the intervals of its storms only. An outage is neutral (it is
    dead at both gaps), and so is the end of the record (no interval ends after the last reading at either).

    Returns ``{'expected', 'stored', 'stored_frac'}`` (``stored_frac`` None when nothing is expected), or with
    ``monthly`` one such dict per calendar month (UTC) of the labels, with ``month`` and ``straddled`` (always None:
    the rows read like ``monthly_fit``'s). Used by the assessment and by the runner's alarm, so the two cannot drift."""
    te, _ = resample(times, values, statistic='sum', freq=freq, events=True, max_gap=live_gap)
    ts, _ = resample(times, values, statistic='sum', freq=freq, events=True, max_gap=max_gap)

    def row(ne, ns):
        return {'expected': int(ne), 'stored': int(ns), 'stored_frac': (ns / ne) if ne else None}

    if not monthly:
        return row(te.size, ts.size)
    me, ms = te.astype(_MONTH), ts.astype(_MONTH)
    return [{'month': str(m), **row((me == m).sum(), (ms == m).sum()), 'straddled': None} for m in np.unique(me)]


def subhourly_series(times, values, *, statistic, freq, start=None, slot=None, round_to=None, window_start=None):
    """A station's series at ``freq``: readings from ``start`` (inclusive; None keeps them all), through
    the resampler, marked at the station's ``slot`` for a sum. ``start`` comes from config (the assessment
    proposes it, a human confirms it); the first-stamp rule keeps the boundary safe for a sum. The same
    path serves an hourly sum (``start=None``), so the hourly and subhourly products of one station are
    marked by one rule; its protect step depends on ``freq``, so in an irregular month the two can still
    place different markers.

    ``slot`` is the station's logging interval from the same config. For a sum, each left-out slot
    is then marked, so the reading after it is judged as its own slot, except where the reading
    straddles in the unmarked series or sits off the slot grid: no marker may vouch for a reading
    coarser than ``slot`` (it would be stored whole in one interval), so those are judged by their
    own spacing and refused. ``window_start`` is the fetch window's start for an update run (never
    earlier than the true one): slots are marked from there, so the first reading after a dry spell
    or an outage inside the window is kept."""
    _check_statistic(statistic)
    t = np.asarray(times).astype('datetime64[us]')
    v = np.asarray(values, dtype='float64')
    if start is not None:
        keep = t >= np.datetime64(start, 'us')
        t, v = t[keep], v[keep]
        if window_start is not None:
            window_start = max(np.datetime64(window_start, 'us'), np.datetime64(start, 'us'))
    t, v = _build_input(t, v, statistic, _freq_us(freq), slot=slot, round_to=round_to, gap_multiplier=3.0,
                        max_gap=None, start=window_start)  # fmt: skip
    return resample(t, v, statistic=statistic, freq=freq, round_to=round_to)
