"""NEMS quality codes: the ancillary plane's declaration, the ranking, and the per-interval worst code.

Moved here from ``envlib-ingest-ecan-env`` (``common.code_key``/``decode_code_key``/``QUALITY_CODE`` and
``graphql/source.hourly_min_code``) when a second source (GDC) needed them; ECan's copies are unchanged.

**Worst, not smallest.** NEMS codes are not ordered by number: 200 ("not yet verified") is better than 300
("estimated or synthetic"), so a minimum over raw codes would let a 200 hide a 300 in the same interval.
``code_key`` maps each code to ``rank * 1000 + code``, whose minimum is the worst code and which inverts
exactly (codes are below 1000). Code 0 is not a NEMS code; councils such as GDC use it for "not yet
processed", so it ranks with 200 (unverified) and, by its smaller code, just below it.

**Which readings count for an interval** is the resampler's own rule for each statistic, keyed on the labels
it returned (the coverage decision is never re-derived here):

- ``'mean'``: the trapezoid over ``[L, L + freq)`` uses both endpoints of every segment that overlaps it and
  is not a hole by the resampler's gap rule; a reading across a hole is never counted.
- ``'sum'``: right-closed, so the readings in ``(L, L + freq]``. An event sum (``events=True``) adds both ends
  of every alive segment overlapping the interval, so a dry interval bridged by heartbeats has a code.
- ``'point'``: the reading at ``L``.
"""

from __future__ import annotations

import logging

import numpy as np

from envlib_ingest_base.resample import _freq_us, _gap_thresholds

logger = logging.getLogger(__name__)

# The ancillary declaration for build_local(ancillary={'quality_code': QUALITY_CODE}). Stored as a packed
# float (the toolkit's merge and QC are NaN-based); the bounds reject a leaked int16 sentinel (32767) or
# fill (-9999). No flag_values: real records carry intermediates (520).
QUALITY_CODE = {
    'units': '1',
    'precision': 0,
    'min_value': 0,
    'max_value': 1000,
    'attrs': {
        'standard_name': 'quality_flag',
        'long_name': 'NEMS quality code',
        'references': 'https://www.lawa.org.nz/media/16580/nems-quality-code-schema-2013-06-1-.pdf',
        'comment': 'The worst code (NEMS ranking: 100, 300, 0 and 200, 400, 500 and 520, 600) among the readings '
        'that contribute to each value. 0 means not yet processed by the source.',
    },
}

# Ranked by usability, WORST first. 520 ranks with 500 (Mike, 2026-10-13); 0 with 200 (Mike, 2026-12-01).
NEMS_RANK = {100: 1, 300: 2, 0: 3, 200: 3, 400: 4, 500: 5, 520: 5, 600: 6}
_RANK_SCALE = 1000


def code_key(codes, *, strict: bool = True):
    """Codes -> keys whose minimum is the worst code (``rank * 1000 + code``).

    ``strict`` (the default, for supervised builds) raises on NaN or on a code outside ``NEMS_RANK``.
    With ``strict=False`` (a scheduled update), such codes become NaN keys, which drop out of a worst-of
    reduction, and are logged; an unranked code must not stop a run.
    """
    c = np.asarray(codes, dtype='float64')
    known = np.isin(c, list(NEMS_RANK))
    if not known.all():
        bad = sorted(set(np.unique(c[~known & ~np.isnan(c)]).tolist()))
        n_nan = int(np.isnan(c).sum())
        msg = f'{n_nan} NaN quality code(s); code(s) {bad} are not in NEMS_RANK {sorted(NEMS_RANK)}'
        if strict:
            raise ValueError(msg)
        logger.warning('%s; ignored', msg)
    ranks = np.full(c.shape, np.nan)
    if known.any():
        ranks[known] = np.vectorize(NEMS_RANK.__getitem__, otypes=['float64'])(c[known])
    return ranks * _RANK_SCALE + np.where(known, c, np.nan)


def decode_code_key(keys):
    """The inverse of ``code_key``; NaN stays NaN (an interval with no contributing code)."""
    k = np.asarray(keys, dtype='float64')
    return np.where(np.isnan(k), np.nan, np.mod(k, _RANK_SCALE))


def interval_worst_code(
    times,
    codes,
    labels,
    freq,
    *,
    statistic: str,
    strict: bool = True,
    gap_multiplier=3.0,
    max_gap=None,
    events: bool = False,
):
    """The worst NEMS code among the readings that contribute to each output interval.

    ``times``/``codes``: the readings exactly as the resampler saw them (sorted, rounded the same way; a
    duplicate stamp keeps its worst code). ``labels``: the interval starts ``resample`` returned. ``freq``:
    the interval (a numpy timedelta or a string such as ``'10min'``). ``gap_multiplier``/``max_gap``: the
    resampler's gap rule, as passed to ``resample`` (a mean never uses a reading across a hole). Returns
    decoded codes, one per label, NaN where no contributing reading had a code.

    ``events=True`` (a sum, with the event sum's ``max_gap``): the readings in ``(L, L + freq]`` plus both
    ends of every alive segment (no longer than ``max_gap``) that overlaps the interval, because an event
    sum's value rests on the logger being alive across it. A dry interval with no reading inside then
    carries the codes of the readings that bracket it, never NaN.
    """
    if events and (statistic != 'sum' or max_gap is None):
        msg = f'events=True needs statistic sum and the event max_gap (got {statistic!r}, max_gap={max_gap!r})'
        raise ValueError(msg)
    t = np.asarray(times).astype('datetime64[us]').astype('int64')
    lab = np.asarray(labels).astype('datetime64[us]').astype('int64')
    f = int(_freq_us(freq))
    keys = code_key(codes, strict=strict)
    if t.size == 0 or lab.size == 0:
        return np.full(lab.size, np.nan)
    order = np.argsort(t, kind='stable')
    t, keys = t[order], keys[order]
    t, inv = np.unique(t, return_inverse=True)
    worst = np.full(t.size, np.nan)
    np.fmin.at(worst, inv, keys)
    n = t.size
    if statistic == 'point':
        pos = np.clip(np.searchsorted(t, lab), 0, n - 1)
        out = np.where(t[pos] == lab, worst[pos], np.nan)
    elif statistic == 'mean':
        out = _mean_worst(t, worst, lab, f, gap_multiplier, max_gap)
    elif statistic == 'sum':
        # (L, L + freq]: a reading at L + freq belongs to the interval it ends
        out = _bin_min(lab, ((t - 1) // f) * f, worst)
        if events:  # the alive segments' ends too (the event sum's coverage rule, gap absolute)
            out = np.fmin(out, _mean_worst(t, worst, lab, f, gap_multiplier, max_gap))
    else:
        msg = f'statistic must be point, mean or sum, got {statistic!r}'
        raise ValueError(msg)
    return decode_code_key(out)


def _mean_worst(t, worst, labels, f, gap_multiplier, max_gap):
    """The trapezoid over [L, L + f) uses both endpoints of every segment that overlaps the interval and is
    not a hole by the resampler's gap rule (``_gap_thresholds``, ``seg_dur > thr``); so does the code."""
    out = np.full(labels.size, np.nan)
    if t.size < 2:  # noqa: PLR2004 - a segment needs two readings
        return out
    seg = np.diff(t)
    _med, thr = _gap_thresholds(seg, max_gap, gap_multiplier)
    ok = np.flatnonzero(seg <= thr)
    if ok.size == 0:
        return out
    a, b = t[ok], t[ok + 1]
    key = np.fmin(worst[ok], worst[ok + 1])
    first = (a // f) * f  # the interval holding the segment's start
    last = ((b - 1) // f) * f  # the interval holding its last instant (a segment ending at L + f stays out of L + f)
    n = (last - first) // f + 1
    bins = np.repeat(first, n) + (np.arange(int(n.sum())) - np.repeat(np.cumsum(n) - n, n)) * f
    return _bin_min(labels, bins, np.repeat(key, n))


def _bin_min(labels, bins, keys):
    """The minimum key per label over (bin, key) pairs; NaN where a label has none."""
    out = np.full(labels.size, np.nan)
    pos = np.searchsorted(labels, bins)
    hit = pos < labels.size
    hit[hit] &= labels[pos[hit]] == bins[hit]
    np.fmin.at(out, pos[hit], keys[hit])
    return out
