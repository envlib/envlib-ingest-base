"""Golden tests for the resampler: frozen hand-computed expected values.

These assert exactness (not a live cross-call to tethys, which can't run in this env).
The key correctness properties: exact trapezoidal time-weighting for irregular spacing, no
interpolation/contamination across gaps, and the numpy input-conversion guardrails (no
silent wrapping, documented None/nan asymmetries, loud freq parsing).
"""

import datetime

import numpy as np
import pandas as pd
import pytest

from envlib_ingest_base.resample import _freq_us, _straddled_labels, mark_missing_slots, resample


def dts(*strs):
    return np.array(strs, dtype='datetime64[us]')


def _rs(*args, **kwargs):  # sum-statistic shorthand for the accumulation fixtures
    return resample(*args, statistic='sum', **kwargs)


def check(result, times, values):
    t, v = result
    assert np.array_equal(t, dts(*times))
    np.testing.assert_allclose(v, values, rtol=0, atol=1e-9)


# --- golden values (identical to the pandas-based implementation) ---


def test_mean_regular_15min_is_exact_hourly_mean():
    # linear ramp 0,1,2,...,8 at 15-min spacing over [00:00, 02:00]
    times = dts(
        '2020-01-01 00:00',
        '2020-01-01 00:15',
        '2020-01-01 00:30',
        '2020-01-01 00:45',
        '2020-01-01 01:00',
        '2020-01-01 01:15',
        '2020-01-01 01:30',
        '2020-01-01 01:45',
        '2020-01-01 02:00',
    )
    check(resample(times, np.arange(9.0)), ('2020-01-01 00:00', '2020-01-01 01:00'), [2.0, 6.0])


def test_mean_irregular_is_time_weighted_not_equal_weight():
    # 10@:00, 20@:15, 100@:00(next). True time-weighted = 48.75; equal-weight (tethys) = 37.5.
    t, v = resample(dts('2020-01-01 00:00', '2020-01-01 00:15', '2020-01-01 01:00'), [10.0, 20.0, 100.0])
    check((t, v), ('2020-01-01 00:00',), [48.75])
    # explicitly NOT the equal-weight-of-segment-midpoints answer
    assert v[0] != 37.5


def test_mean_gap_drops_hours_without_contamination():
    # hourly 0s, then a 10h outage, resume at 120. Hour 02:00 must be absent (not ramped to 6.0).
    times = dts('2020-01-01 00:00', '2020-01-01 01:00', '2020-01-01 02:00', '2020-01-01 12:00', '2020-01-01 13:00')
    t, v = resample(times, [0.0, 0.0, 0.0, 120.0, 120.0])
    check((t, v), ('2020-01-01 00:00', '2020-01-01 01:00', '2020-01-01 12:00'), [0.0, 0.0, 120.0])
    # the contaminated hour tethys would emit is gone
    assert dts('2020-01-01 02:00')[0] not in t


def test_mean_60min_cadence():
    t, v = resample(dts('2020-01-01 00:00', '2020-01-01 01:00', '2020-01-01 02:00'), [10.0, 20.0, 30.0])
    check((t, v), ('2020-01-01 00:00', '2020-01-01 01:00'), [15.0, 25.0])


def test_mean_duplicate_timestamps_collapse_by_mean():
    times = dts('2020-01-01 00:00', '2020-01-01 00:00', '2020-01-01 01:00')
    vals = [10.0, 20.0, 40.0]  # dup at 00:00 -> mean 15; then [15@:00, 40@1:00] -> (15+40)/2
    check(resample(times, vals), ('2020-01-01 00:00',), [27.5])


def test_mean_single_reading_is_empty():
    t, v = resample(dts('2020-01-01 00:30'), [5.0])
    assert t.size == 0
    assert v.size == 0
    assert t.dtype == np.dtype('datetime64[us]')


def test_mean_partial_first_hour_dropped_by_min_coverage():
    # first hour covered only 00:40->01:00 (20 min < 50%): dropped; next hour full.
    times = dts(
        '2020-01-01 00:40',
        '2020-01-01 00:50',
        '2020-01-01 01:00',
        '2020-01-01 01:20',
        '2020-01-01 01:40',
        '2020-01-01 02:00',
    )
    t, _v = resample(times, [1.0] * 6)
    assert dts('2020-01-01 00:00')[0] not in t
    assert dts('2020-01-01 01:00')[0] in t


def test_sum_outage_is_nan_reported_zero_kept():
    # hourly accumulations timestamped at hour-end; 00-01=0, 01-02=0.5, 02-03=0, gap 03-05, 06-07=1.0.
    # The first reading's hour (00:00) is absent: its slot start is unknowable (first-slot rule).
    times = dts('2020-01-01 01:00', '2020-01-01 02:00', '2020-01-01 03:00', '2020-01-01 07:00')
    t, v = _rs(times, [0.0, 0.5, 0.0, 1.0])
    check(
        (t, v),
        ('2020-01-01 01:00', '2020-01-01 02:00', '2020-01-01 06:00'),
        [0.5, 0.0, 1.0],
    )
    # outage hours never fabricated as 0
    for h in ('03:00', '04:00', '05:00'):
        assert dts(f'2020-01-01 {h}')[0] not in t


def test_sum_messy_timestamps_bin_to_interval_start():
    # in an hourly series, a HH:59:59 reading and a HH:00:00 reading both land on the correct
    # interval-start (the 15:00 reading is the first, so its 14:00 hour is absent)
    times = dts('2020-01-01 15:00:00', '2020-01-01 15:59:59', '2020-01-01 17:00:00', '2020-01-01 18:00:00')
    check(
        _rs(times, [9.0, 0.5, 0.2, 0.3]),
        ('2020-01-01 15:00', '2020-01-01 16:00', '2020-01-01 17:00'),
        [0.5, 0.2, 0.3],
    )


# --- numpy-rewrite guardrails (review fixtures) ---


def test_sum_right_closed_at_us_resolution():
    # a reading exactly ON a boundary closes the earlier interval; +1us opens the next
    times = dts(
        '2020-01-01 00:00', '2020-01-01 01:00:00.000000', '2020-01-01 01:00:00.000001'
    )  # (a leading marker: the first stamp's interval is never output, 0.9.0)
    t, v = resample(times, [np.nan, 1.0, 2.0], statistic='sum', min_coverage=0)
    check((t, v), ('2020-01-01 00:00', '2020-01-01 01:00'), [1.0, 2.0])


def test_mean_pre_1970():
    # negative-us floor division must floor, not truncate toward zero
    times = dts('1969-12-31 22:00', '1969-12-31 23:00', '1970-01-01 00:00')
    check(resample(times, [0.0, 10.0, 20.0]), ('1969-12-31 22:00', '1969-12-31 23:00'), [5.0, 15.0])


def test_sum_pre_1970():
    times = dts('1969-12-31 23:00', '1969-12-31 23:30')
    times = np.concatenate(
        [dts('1969-12-31 22:00'), times]
    )  # (a leading marker: the first stamp's interval is never output, 0.9.0)
    check(_rs(times, [np.nan, 1.0, 2.0], min_coverage=0), ('1969-12-31 22:00', '1969-12-31 23:00'), [1.0, 2.0])


def test_tz_aware_pandas_input_converts_to_utc():
    # the duck-typing promise: a tz-aware DatetimeIndex converts to UTC-naive (12:00 NZST -> 00:00 UTC)
    idx = pd.to_datetime(['2020-01-01 12:00', '2020-01-01 12:15', '2020-01-01 13:00']).tz_localize('Etc/GMT-12')
    check(resample(idx, [10.0, 20.0, 100.0]), ('2020-01-01 00:00',), [48.75])


def test_coarser_datetime64_units_upconvert():
    times_s = np.array(['2020-01-01T00:00', '2020-01-01T01:00', '2020-01-01T02:00'], dtype='datetime64[s]')
    check(resample(times_s, [10.0, 20.0, 30.0]), ('2020-01-01 00:00', '2020-01-01 01:00'), [15.0, 25.0])
    times_us = times_s.astype('datetime64[us]')
    check(resample(times_us, [10.0, 20.0, 30.0]), ('2020-01-01 00:00', '2020-01-01 01:00'), [15.0, 25.0])


def test_far_future_dates_convert_not_wrap():
    # at [ns] a year-3000 string silently wrapped to 1830; at [us] it converts correctly,
    # so a corrupt far-future date stays VISIBLY absurd instead of plausibly historical
    # (daily readings at a daily freq: at '1h' each would straddle 23 boundaries and be absent)
    t, v = _rs(
        ['2999-12-31', '3000-01-01', '3000-01-02'], [np.nan, 1.0, 2.0], freq='D', min_coverage=0
    )  # (a leading marker: the first stamp's interval is never output, 0.9.0)
    assert np.array_equal(t, dts('2999-12-31', '3000-01-01'))
    np.testing.assert_allclose(v, [1.0, 2.0])


def test_times_none_dropped_but_nan_raises():
    # documented asymmetry: None -> NaT -> dropped; a float nan in a times list raises
    check(
        _rs(['2020-01-01 00:00', '2020-01-01 00:30', None], [np.nan, 1.0, 2.0], min_coverage=0),
        ('2020-01-01 00:00',),
        [1.0],
    )  # (a leading marker: the first stamp's interval is never output, 0.9.0)
    with pytest.raises((ValueError, TypeError)):
        _rs(['2020-01-01 00:30', np.nan], [1.0, 2.0])


def test_values_none_dropped_but_string_raises():
    # (for the sum a None value is a missing-slot marker, so it adds nothing and makes no interval)
    t, v = _rs(dts('2020-01-01 00:00', '2020-01-01 00:30', '2020-01-01 01:30'), [None, 1.0, None], min_coverage=0)
    check((t, v), ('2020-01-01 00:00',), [1.0])
    with pytest.raises(ValueError):
        _rs(dts('2020-01-01 00:30'), ['abc'])


def test_round_to_corrects_boundary_jitter():
    # feed stamps 02:00:01 for the true 02:00 reading. Unrounded, that reading's slot
    # (00:59:59, 02:00:01] has the 01:00 and 02:00 boundaries strictly inside it, so every hour
    # it touches is absent (straddle rule) instead of the reading summing into the wrong hour.
    times = dts(
        '2020-01-01 00:00', '2020-01-01 00:59:59', '2020-01-01 02:00:01'
    )  # (a leading marker: the first stamp's interval is never output, 0.9.0)
    t, _v = _rs(times, [np.nan, 1.0, 2.0], min_coverage=0)
    assert dts('2020-01-01 02:00')[0] not in t  # never mis-binned
    assert dts('2020-01-01 01:00')[0] not in t
    check(
        _rs(times, [np.nan, 1.0, 2.0], round_to='1min', min_coverage=0),
        ('2020-01-01 00:00', '2020-01-01 01:00'),
        [1.0, 2.0],
    )


def test_round_to_merges_jittery_duplicates():
    # the same reading served twice as 00:59:59 and 01:00:01: rounding makes them collide,
    # then the duplicate collapse merges them (mean) instead of double-counting into two bins
    times = dts(
        '2020-01-01 00:00', '2020-01-01 00:59:59', '2020-01-01 01:00:01'
    )  # (a leading marker: the first stamp's interval is never output, 0.9.0)
    check(_rs(times, [np.nan, 1.0, 3.0], round_to='1min', min_coverage=0), ('2020-01-01 00:00',), [2.0])
    # unrounded, the second rendering's 2-s slot has the 01:00 boundary strictly inside it, so
    # both hours it touches are absent (straddle rule) rather than double-counted
    t, _v = _rs(times, [np.nan, 1.0, 3.0], min_coverage=0)
    assert t.size == 0


def test_round_to_restores_exact_mean_on_jittered_grid():
    times = dts('2020-01-01 00:00:01', '2020-01-01 00:59:59', '2020-01-01 02:00:01')
    check(
        resample(times, [10.0, 20.0, 30.0], round_to='1min'),
        ('2020-01-01 00:00', '2020-01-01 01:00'),
        [15.0, 25.0],
    )


@pytest.mark.parametrize(
    ('freq', 'us'),
    [
        ('1h', 3_600_000_000),
        ('15min', 900_000_000),
        ('h', 3_600_000_000),
        ('90s', 90_000_000),
        ('2D', 172_800_000_000),
        ('day', 86_400_000_000),
        (np.timedelta64(1, 'h'), 3_600_000_000),
        (datetime.timedelta(hours=1), 3_600_000_000),
    ],
)
def test_freq_parser_accepts(freq, us):
    assert _freq_us(freq) == us


@pytest.mark.parametrize('freq', ['1.5h', '1H', 'T', 'W', '2 days', '2day', '1', '', None])
def test_freq_parser_rejects_loudly(freq):
    with pytest.raises(ValueError, match='unrecognized freq'):
        _freq_us(freq)


def test_sum_5h_bins_are_epoch_anchored():
    # epoch-anchored 5h bins (differs from pandas' start-of-day origin — deliberate, matches mean):
    # 2020-03-04 20:00 is a multiple of 5h since epoch; 01:00 exactly closes that bin.
    times = dts(
        '2020-03-04 19:00', '2020-03-05 01:00', '2020-03-05 02:00'
    )  # (a leading marker: the first stamp's interval is never output, 0.9.0)
    t, v = _rs(times, [np.nan, 1.0, 2.0], freq='5h', min_coverage=0)
    check((t, v), ('2020-03-04 20:00', '2020-03-05 01:00'), [1.0, 2.0])


def test_empty_and_singleton_shapes():
    for t, v in (resample([], []), _rs([], [])):
        assert t.size == 0
        assert v.size == 0
        assert t.dtype == np.dtype('datetime64[us]')
        assert v.dtype == np.dtype('float64')
    # a lone sum reading is the series' first stamp, so its interval is never output, even with the
    # coverage rule disabled (0.9.0: before, min_coverage=0 kept it; mean needs >= 2 points always)
    t, v = _rs(dts('2020-01-01 00:30'), [2.5])
    assert t.size == 0
    assert _rs(dts('2020-01-01 00:30'), [2.5], min_coverage=0)[0].size == 0


# --- Phase-7 fixtures: the local gap rule + the coverage rule (rulings 2026-07-17/18) ---


def test_mean_local_median_survives_regime_change():
    # 30-min logging era followed by a 5-min era (a real station history). A GLOBAL median
    # would classify every normal 30-min step of the early era as a gap and erase the era;
    # the LOCAL median judges each era by its own cadence.
    era_a = np.datetime64('2020-01-01T00:00', 'us') + np.timedelta64(30, 'm') * np.arange(13)  # 00:00..06:00
    era_b = np.datetime64('2020-01-01T06:05', 'us') + np.timedelta64(5, 'm') * np.arange(24)  # 06:05..08:00
    times = np.concatenate([era_a, era_b])
    t, v = resample(times, np.full(times.size, 10.0))
    assert np.array_equal(t, dts(*(f'2020-01-01 0{h}:00' for h in range(8))))
    np.testing.assert_allclose(v, 10.0)


def test_mean_short_outage_not_bridged_below_freq():
    # 5-min site with a 30-min outage inside one hour (the review's fabricated-ramp case).
    # The gap rule runs on the DATA's clock (no freq floor): the outage is a hole, never
    # interpolated — the hour is judged on its genuinely covered halves, not a bridged ramp.
    times = dts(*(f'2020-01-01 00:{m:02d}' for m in (0, 5, 10, 15, 45, 50, 55)), '2020-01-01 01:00')
    vals = [0.0, 0.0, 0.0, 0.0, 100.0, 100.0, 100.0, 100.0]
    t, _v = resample(times, vals)  # default 0.75: the half-covered hour is absent
    assert t.size == 0
    t, v = resample(times, vals, min_coverage=0.4)
    check((t, v), ('2020-01-01 00:00',), [50.0])  # covered halves only: (0*15 + 100*15)/30


def test_sum_partial_coverage_is_absent_not_undercount():
    # 5-min rain: an hour holding only 6 of its 12 slots must NOT publish a half-hour
    # total as an hourly total; a fully-slotted hour is kept; a lone post-outage slot
    # covers one native tick and is nowhere near an hourly total.
    # (a leading 01:00 reading opens the series: the first reading's hour is absent by rule)
    full = [f'2020-01-01 01:{m:02d}' for m in (5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55)]
    half = [f'2020-01-01 02:{m:02d}' for m in (5, 10, 15, 20, 25, 30)]
    times = dts('2020-01-01 01:00', *full, '2020-01-01 02:00', *half, '2020-01-01 06:00')
    t, v = _rs(times, [0.1] * 20)
    assert dts('2020-01-01 01:00')[0] in t  # 12/12 slots -> kept
    np.testing.assert_allclose(v[t == dts('2020-01-01 01:00')[0]], [1.2])
    assert dts('2020-01-01 02:00')[0] not in t  # 6/12 slots -> absent, not 0.6
    assert dts('2020-01-01 05:00')[0] not in t  # lone post-outage slot -> absent


@pytest.mark.parametrize(
    'freq',
    [
        '0min',
        '0h',
        '0s',
        np.timedelta64(0, 'h'),
        np.timedelta64(-1, 'h'),
        np.timedelta64('NaT'),
        np.timedelta64(1, 'M'),
        datetime.timedelta(0),
    ],
)
def test_freq_parser_rejects_degenerate_durations(freq):
    # a '0min' config typo must never silently collapse a series onto the epoch
    with pytest.raises(ValueError, match='freq'):
        _freq_us(freq)


def test_sum_skipped_slots_never_credited_as_covered():
    # per-slot totals: a reading after skipped slots covers only its own slot. An hour with
    # 8 of 12 five-minute slots (gaps below the hole threshold!) is 40/60 covered -> absent;
    # 9 of 12 is exactly 0.75 -> kept.
    # (a leading 00:00 reading opens the series: the first reading's hour is absent by rule)
    hour0 = [f'2020-01-01 00:{m:02d}' for m in (5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55)]
    eight = [f'2020-01-01 01:{m:02d}' for m in (5, 10, 20, 25, 35, 40, 50, 55)]
    times = dts('2020-01-01 00:00', *hour0, '2020-01-01 01:00', *eight)
    t, _v = _rs(times, [0.1] * 21)
    assert dts('2020-01-01 00:00')[0] in t  # full hour kept
    assert dts('2020-01-01 01:00')[0] not in t  # 8/12 slots -> absent, not published as a total
    nine = [f'2020-01-01 01:{m:02d}' for m in (5, 10, 20, 25, 35, 40, 45, 50, 55)]
    times9 = dts('2020-01-01 00:00', *hour0, '2020-01-01 01:00', *nine)
    t9, v9 = _rs(times9, [0.1] * 22)
    assert dts('2020-01-01 01:00')[0] in t9  # 9/12 = 0.75 exactly -> kept (inclusive)
    np.testing.assert_allclose(v9[t9 == dts('2020-01-01 01:00')[0]], [0.9])


def test_mean_local_median_short_edge_era():
    # a SHORT era (< window/2 segments) at the series START must be judged by its own
    # cadence: 7 x 30-min segments then a long 5-min era. A fixed nearest-full-window edge
    # median would be swamped by the 5-min majority and erase the early era wholesale.
    era_a = np.datetime64('2020-01-01T00:00', 'us') + np.timedelta64(30, 'm') * np.arange(8)  # 00:00..03:30
    era_b = np.datetime64('2020-01-01T03:35', 'us') + np.timedelta64(5, 'm') * np.arange(31)  # 03:35..06:05
    times = np.concatenate([era_a, era_b])
    t, v = resample(times, np.full(times.size, 10.0))
    for h in range(6):
        assert dts(f'2020-01-01 0{h}:00')[0] in t  # early 30-min hours survive
    np.testing.assert_allclose(v, 10.0)


def test_statistic_dispatch():
    with pytest.raises(ValueError, match='unsupported statistic'):
        resample(dts('2020-01-01 00:30'), [1.0], statistic='median')
    with pytest.raises(ValueError, match='unsupported statistic'):
        resample(dts('2020-01-01 00:30'), [1.0], statistic=None)


# --- statistic='point': identity pass-through ---


def _rp(*args, **kwargs):
    return resample(*args, statistic='point', **kwargs)


def test_point_keeps_on_grid_values_untouched():
    # values a mean engine would change (a spike between two lows) must come back bit-identical
    times = dts('2020-01-01 00:00', '2020-01-01 00:15', '2020-01-01 00:30', '2020-01-01 00:45')
    values = np.array([1.0, 1000.0, 1.0, 0.1234])
    t, v = _rp(times, values, freq='15min')
    assert np.array_equal(t, times)
    assert np.array_equal(v, values)  # exact, not allclose


def test_point_drops_off_grid_readings():
    times = dts('2020-01-01 00:00', '2020-01-01 00:07', '2020-01-01 00:15')
    check(_rp(times, [1.0, 2.0, 3.0], freq='15min'), ('2020-01-01 00:00', '2020-01-01 00:15'), [1.0, 3.0])


def test_point_never_fills_absent_stamps():
    # a missing 00:15 stays missing: nothing is interpolated into the hole
    times = dts('2020-01-01 00:00', '2020-01-01 00:30')
    check(_rp(times, [1.0, 3.0], freq='15min'), ('2020-01-01 00:00', '2020-01-01 00:30'), [1.0, 3.0])


def test_point_duplicate_stamp_raises():
    with pytest.raises(ValueError, match='duplicate timestamp'):
        _rp(dts('2020-01-01 00:15', '2020-01-01 00:15'), [1.0, 2.0], freq='15min')


def test_point_duplicate_after_rounding_raises():
    # two jittery renderings of one stamp collide under round_to and must not be averaged
    with pytest.raises(ValueError, match='duplicate timestamp'):
        _rp(dts('2020-01-01 00:14:59', '2020-01-01 00:15:01'), [1.0, 2.0], freq='15min', round_to='1min')


def test_point_round_to_freq_snaps_jitter():
    t, v = _rp(dts('2020-01-01 00:14:59', '2020-01-01 00:30:01'), [1.0, 2.0], freq='15min', round_to='15min')
    check((t, v), ('2020-01-01 00:15', '2020-01-01 00:30'), [1.0, 2.0])


def test_point_pre_1970_on_grid():
    check(_rp(dts('1957-12-17 04:30', '1957-12-17 04:37'), [5.0, 6.0], freq='15min'), ('1957-12-17 04:30',), [5.0])


def test_point_drops_nan_and_handles_empty():
    check(_rp(dts('2020-01-01 00:00', '2020-01-01 00:15'), [np.nan, 2.0], freq='15min'), ('2020-01-01 00:15',), [2.0])
    t, v = _rp(dts(), [], freq='15min')
    assert t.size == 0 and v.size == 0


# --- the straddle and first-slot rules (0.9.0; review round hilltop-plan-1) ---


def _per_slot_totals(start, end, native_min, seed=0):
    """A truth model built the way a per-slot-total rain gauge reports: random 1-min rain over
    (start, end], read every ``native_min`` minutes as the total since the previous reading.
    Returns the readings and the 1-min truth, both as (int64 us stamps, values)."""
    rng = np.random.default_rng(seed)
    minute = np.timedelta64(1, 'm')
    t1 = np.arange(start + minute, end + minute, minute).astype('datetime64[us]')
    r1 = np.where(rng.random(t1.size) < 0.3, rng.integers(1, 6, t1.size) * 0.1, 0.0)
    k = native_min
    stamps = t1[k - 1 :: k]
    totals = r1[: stamps.size * k].reshape(-1, k).sum(axis=1)
    return (stamps, totals), (t1, r1)


def _true_sums(truth, labels, freq):
    t1, r1 = truth
    step = np.timedelta64(_freq_us(freq), 'us')
    return np.array([r1[(t1 > lab) & (t1 <= lab + step)].sum() for lab in labels])


def test_sum_ten_minute_totals_at_five_minutes_store_nothing():
    # the 2026-11-28 misplacement: each 10-min total used to land whole in the second 5-min slot
    t = np.arange(np.datetime64('2026-11-20T00:10'), np.datetime64('2026-11-20T01:10'), np.timedelta64(10, 'm'))
    tt, _v = _rs(t, np.ones(t.size), freq='5min')
    assert tt.size == 0
    # the straddle and first-stamp rules are unconditional (not coverage rules): min_coverage=0
    # stores nothing either
    tt, _v = _rs(t, np.ones(t.size), freq='5min', min_coverage=0)
    assert tt.size == 0


def test_sum_daily_reads_at_hourly_store_nothing():
    # Kanakanaia 1946: manual 09:00 reads of the day's rain must not become one wet hour each
    t = np.arange(np.datetime64('1946-08-02T09:00'), np.datetime64('1946-08-12T09:00'), np.timedelta64(1, 'D'))
    tt, _v = _rs(t, np.full(t.size, 10.0), freq='1h')
    assert tt.size == 0


def test_sum_three_hourly_at_hourly_store_nothing():
    t = np.arange(np.datetime64('1995-03-01T03:00'), np.datetime64('1995-03-03T00:00'), np.timedelta64(3, 'h'))
    tt, _v = _rs(t, np.full(t.size, 2.0), freq='1h')
    assert tt.size == 0


@pytest.mark.parametrize('native_min', [1, 5, 10, 15, 30, 60, 180, 1440])
@pytest.mark.parametrize('freq', ['5min', '15min', '1h'])
def test_sum_never_stores_a_wrong_total(native_min, freq):
    # the property the straddle rule exists for: whatever the native interval, every interval
    # that IS stored equals the true sum; and when the native interval divides freq, every
    # interval but the first is stored
    start, end = np.datetime64('2026-01-01T00:00'), np.datetime64('2026-01-03T00:00')
    (st, sv), truth = _per_slot_totals(start, end, native_min, seed=native_min)
    tt, vv = _rs(st, sv, freq=freq)
    np.testing.assert_allclose(vv, _true_sums(truth, tt, freq), atol=1e-9)
    f_min = _freq_us(freq) // 60_000_000
    if f_min % native_min == 0:
        n_slots = int((end - start) / np.timedelta64(f_min, 'm'))
        assert tt.size == n_slots - 1
        assert tt[0] == (start + np.timedelta64(f_min, 'm')).astype('datetime64[us]')
    if native_min > f_min or f_min % native_min:
        assert tt.size < int((end - start) / np.timedelta64(f_min, 'm')) - 1  # misfits lose slots, never values


def test_sum_one_minute_totals_unchanged_at_five_minutes_and_hourly():
    start, end = np.datetime64('2026-06-25T00:00'), np.datetime64('2026-06-25T06:00')
    (st, sv), truth = _per_slot_totals(start, end, 1, seed=3)
    for freq, n in (('5min', 72), ('1h', 6)):
        tt, vv = _rs(st, sv, freq=freq)
        assert tt.size == n - 1  # every interval but the first
        np.testing.assert_allclose(vv, _true_sums(truth, tt, freq), atol=1e-9)


def test_sum_lone_off_grid_reading_is_kept_and_summed():
    # a manual edit stamped 01:03:58 inside a 1-min era: its rain belongs to the 01:00 slot and
    # must be counted there (the rejected plan dropped it, which turned the sum into an undercount)
    t = np.arange(np.datetime64('2026-01-01T00:00'), np.datetime64('2026-01-01T02:01'), np.timedelta64(1, 'm'))
    t = t.astype('datetime64[s]')
    t[64] = np.datetime64('2026-01-01T01:03:58')  # replaces 01:04:00
    v = np.full(t.size, 0.2)
    tt, vv = _rs(t, v, freq='5min')
    got = dict(zip(tt.astype('datetime64[m]').astype(str), vv, strict=True))
    assert got['2026-01-01T01:00'] == pytest.approx(1.0)


def test_sum_window_starting_mid_interval_does_not_publish_its_first_interval():
    # a fetch window starting 02:10 holds only 50 of the 02:00 hour's 60 minutes; published,
    # 5.1 would overwrite the stored 6.0 (OPEN_WORK "Rain: the first hour of every fetch
    # window is stored truncated")
    t = np.arange(np.datetime64('2026-11-20T02:10'), np.datetime64('2026-11-20T04:01'), np.timedelta64(1, 'm'))
    tt, vv = _rs(t, np.full(t.size, 0.1), freq='1h')
    check((tt, vv), ('2026-11-20 03:00',), [6.0])


def test_sum_partial_first_hourly_total_is_dropped():
    # ECan's endpoint 78 returns a PARTIAL total for the hour a request window starts in: the
    # first reading looks like a full hourly total and must not be published
    t = dts('2026-10-26 12:00', '2026-10-26 13:00', '2026-10-26 14:00')
    check(_rs(t, [0.5, 4.0, 6.0]), ('2026-10-26 12:00', '2026-10-26 13:00'), [4.0, 6.0])


def test_sum_era_change_does_not_carry_the_previous_eras_total():
    # a 10-min era runs into a 5-min era at 08:00; a series cut to start AT 08:00 (inclusive)
    # opens with a 10-min total, which must not be stored in a 5-min interval
    t10 = np.arange(np.datetime64('2026-01-01T06:00'), np.datetime64('2026-01-01T08:01'), np.timedelta64(10, 'm'))
    t5 = np.arange(np.datetime64('2026-01-01T08:05'), np.datetime64('2026-01-01T09:01'), np.timedelta64(5, 'm'))
    t = np.concatenate([t10, t5]).astype('datetime64[us]')
    v = np.concatenate([np.full(t10.size, 1.0), np.full(t5.size, 0.5)])
    cut = t >= np.datetime64('2026-01-01T08:00')
    tt, vv = _rs(t[cut], v[cut], freq='5min')
    assert dts('2026-01-01 07:55')[0] not in tt
    np.testing.assert_allclose(vv, 0.5)
    # and over the whole series, the 10-min era stores nothing at 5 min
    tt, vv = _rs(t, v, freq='5min')
    assert tt.min() >= dts('2026-01-01 08:00')[0]
    np.testing.assert_allclose(vv, 0.5)


def test_straddled_labels_cover_every_interval_the_slot_touches():
    us = lambda x: np.asarray(dts(*x)).astype('int64')  # noqa: E731
    five, hour = _freq_us('5min'), _freq_us('1h')
    lab = lambda t, f: ((t - 1) // f) * f  # noqa: E731
    # a 10-min slot (00:50, 01:00] at 5 min touches the 00:50 and 00:55 intervals
    t = us(['2026-01-01 01:00'])
    got = _straddled_labels(t, lab(t, five), np.array([600e6]), five)
    assert np.array_equal(got.astype('datetime64[us]'), dts('2026-01-01 00:50', '2026-01-01 00:55'))
    # a daily read at 09:00 touches all 24 hours from 09:00 the day before
    t = us(['1946-08-03 09:00'])
    got = _straddled_labels(t, lab(t, hour), np.array([86_400e6]), hour)
    assert got.size == 24
    assert got[0] == us(['1946-08-02 09:00'])[0]
    assert got[-1] == us(['1946-08-03 08:00'])[0]
    # an on-grid 5-min slot (00:55, 01:00] at 5 min touches nothing: the 00:55 boundary is its
    # start, not strictly inside it
    t = us(['2026-01-01 01:00'])
    assert _straddled_labels(t, lab(t, five), np.array([300e6]), five).size == 0


# --- missing-slot markers: a source that knows its slot says which slots are missing (0.9.0) ---


def _hourly_with_skips():
    # the shape of ECan site 315910 (2026-11-21..28): true hourly totals on the hour, with many hours
    # left out (gaps of 2-4 h). Each reading is its own hour's total; a left-out hour is missing.
    gaps_h = [1, 2, 1, 1, 2, 3, 1, 2, 1, 3, 1, 1, 2, 1, 2, 4, 1, 2, 1, 1, 3, 2, 1, 1, 2, 1, 1, 3, 1, 2]
    t = np.datetime64('2026-11-21T00:00', 'us') + np.cumsum(gaps_h) * np.timedelta64(1, 'h')
    return t, np.round(np.arange(t.size) * 0.1 % 1.3, 1)


def test_sum_hourly_totals_with_left_out_hours_need_markers():
    t, v = _hourly_with_skips()
    # unmarked, the typical spacing reads 2 h where hours are often left out, so readings after a
    # left-out hour straddle and are refused: absent hours, never wrong ones
    tt, vv = _rs(t, v, freq='1h')
    assert 0 < tt.size < t.size - 1
    np.testing.assert_allclose(vv, v[np.isin(t - np.timedelta64(1, 'h'), tt)])
    # marked, every reading but the first is stored in its own hour, unchanged
    tt, vv = _rs(*mark_missing_slots(t, v, '1h'), freq='1h')
    np.testing.assert_array_equal(tt, t[1:] - np.timedelta64(1, 'h'))
    np.testing.assert_allclose(vv, v[1:])


def test_sum_markers_resolve_every_other_slot_left_out():
    # an hourly gauge leaving out every other hour looks 2-hourly by its stamps alone: refused
    # unmarked (the documented limit), stored once its source marks the left-out hours
    t = np.arange(np.datetime64('2026-01-01T02:00'), np.datetime64('2026-01-03T00:00'), np.timedelta64(2, 'h'))
    t = t.astype('datetime64[us]')
    assert _rs(t, np.full(t.size, 1.0), freq='1h')[0].size == 0
    tt, vv = _rs(*mark_missing_slots(t, np.full(t.size, 1.0), '1h'), freq='1h')
    np.testing.assert_array_equal(tt, t[1:] - np.timedelta64(1, 'h'))
    np.testing.assert_allclose(vv, 1.0)


def test_sum_markers_stop_skipped_slots_being_credited_as_measured():
    # 5-min rain leaving out 5 of every 12 slots, alternately: the typical spacing is 10 min, so
    # unmarked each reading is credited 10 min and the hour publishes as complete (a 0.8.x
    # undercount). Marked, each reading covers its own 5 min: 35/60, absent.
    t = np.arange(np.datetime64('2026-01-01T00:05'), np.datetime64('2026-01-01T06:05'), np.timedelta64(5, 'm'))
    keep = np.isin(np.arange(t.size) % 12, [1, 3, 5, 7, 9], invert=True)
    t, v = t[keep].astype('datetime64[us]'), np.full(int(keep.sum()), 0.1)
    assert _rs(t, v, freq='1h')[0].size > 0  # unmarked: published
    assert _rs(*mark_missing_slots(t, v, '5min'), freq='1h')[0].size == 0


def test_sum_marker_rules():
    m = np.nan
    # a marker makes no interval of its own, adds nothing, and never averages into a reading
    t = dts('2026-01-01 01:00', '2026-01-01 02:00', '2026-01-01 03:00', '2026-01-01 03:00', '2026-01-01 04:00')
    check(_rs(t, [1.0, m, 2.0, m, 3.0]), ('2026-01-01 02:00', '2026-01-01 03:00'), [2.0, 3.0])
    # a LEADING marker bounds the first reading's slot, so that reading's interval is kept
    t = dts('2026-01-01 01:00', '2026-01-01 02:00', '2026-01-01 03:00')
    check(_rs(t, [m, 2.0, 3.0]), ('2026-01-01 01:00', '2026-01-01 02:00'), [2.0, 3.0])
    # a marker never straddles: a marked missing 10-min slot at 5 min refuses nothing by itself
    t = dts('2026-01-01 00:05', '2026-01-01 00:10', '2026-01-01 00:15', '2026-01-01 00:20')
    check(_rs(t, [1.0, m, 1.0, 1.0], freq='5min'), ('2026-01-01 00:10', '2026-01-01 00:15'), [1.0, 1.0])
    # markers only: nothing
    assert _rs(dts('2026-01-01 01:00', '2026-01-01 02:00'), [m, m])[0].size == 0
    # mean and point are unchanged: NaN is dropped there as before
    check(resample(dts('2026-01-01 00:00', '2026-01-01 00:30', '2026-01-01 01:00'), [0.0, m, 10.0]),
          ('2026-01-01 00:00',), [5.0])  # fmt: skip


def test_mark_missing_slots():
    # 03:20 lies in the hour ending 04:00, so that hour is present; 02:00 and 05:00 are marked
    t = dts('2026-01-01 01:00', '2026-01-01 03:00', '2026-01-01 03:20', '2026-01-01 06:00')
    tt, vv = mark_missing_slots(t, [1.0, 2.0, 9.0, 3.0], '1h')
    assert tt.astype('datetime64[m]').astype(str).tolist() == [
        '2026-01-01T01:00', '2026-01-01T02:00', '2026-01-01T03:00', '2026-01-01T03:20',
        '2026-01-01T05:00', '2026-01-01T06:00',
    ]  # fmt: skip
    np.testing.assert_array_equal(np.isnan(vv), [False, True, False, False, True, False])
    # ECan's stamping: hourly totals at HH:59 or HH:00 leave no hour marked; a series ending off the
    # grid still has its last left-out hour marked
    t = dts('2026-01-01 10:59:59', '2026-01-01 12:00', '2026-01-01 12:59:59', '2026-01-01 15:59:59')
    tt, vv = mark_missing_slots(t, [1.0, 2.0, 3.0, 4.0], '1h', round_to='1min')
    assert tt[np.isnan(vv)].astype('datetime64[m]').astype(str).tolist() == ['2026-01-01T14:00', '2026-01-01T15:00']
    assert np.array_equal(tt[~np.isnan(vv)], t)  # readings keep their own stamps
    assert mark_missing_slots(np.array([], 'datetime64[us]'), [], '1h')[0].size == 0


# --- review round hilltop-code-1: the first stamp, and what a marker may vouch for ---


def test_sum_leading_marker_inside_an_interval_does_not_publish_it():
    # a window opening at 10:07 whose first stamp is a marker: the 10:00 hour is still cut by the
    # window, so it must not be published (0.9.0-rc exempted a leading marker and stored 1.0 of 1.2)
    t = np.arange(np.datetime64('2026-01-01T10:10'), np.datetime64('2026-01-01T12:01'), np.timedelta64(5, 'm'))
    v = np.full(t.size, 0.1)
    v[0] = np.nan
    tt, vv = _rs(t.astype('datetime64[us]'), v, freq='1h')
    check((tt, vv), ('2026-01-01 11:00',), [1.2])
    assert dts('2026-01-01 10:00')[0] not in _rs(t.astype('datetime64[us]'), v, freq='1h', min_coverage=0)[0]


def test_sum_late_stamp_is_not_vouched_for_by_a_marker():
    # hourly 1 mm totals with the 05:00 total stamped 05:01:30: a marker at 05:00 would credit that
    # reading 90 s and store 04:00's rain at 05:00 (2.0); guarded, the hours around it are refused
    t = np.arange(np.datetime64('2026-01-01T01:00'), np.datetime64('2026-01-01T08:00'), np.timedelta64(1, 'h'))
    t = t.astype('datetime64[s]')
    t[4] = np.datetime64('2026-01-01T05:01:30')
    v = np.ones(t.size)
    for round_to in ('1min', None):
        mt, mv = mark_missing_slots(t, v, '1h', round_to=round_to)
        assert not np.isnan(mv).any()  # the only empty slot is the one before the late reading
        tt, vv = _rs(mt, mv, freq='1h', round_to=round_to)
        np.testing.assert_allclose(vv, 1.0)  # no hour holds two hours' rain
        assert dts('2026-01-01 05:00')[0] not in tt


def test_mark_missing_slots_protect_keeps_a_marker_from_vouching():
    # a 10-min total among 5-min totals: declared slot='5min', a marker would make it look like one
    # 5-min total; protected, its interval is judged by its own spacing (and refused)
    t = np.arange(np.datetime64('2026-01-01T00:05'), np.datetime64('2026-01-01T02:05'), np.timedelta64(5, 'm'))
    t = np.delete(t, 12).astype('datetime64[us]')  # 01:05 left out: the 01:10 reading holds 10 minutes
    v = np.full(t.size, 0.1)
    v[12] = 0.2
    _mt, mv = mark_missing_slots(t, v, '5min')
    assert np.isnan(mv).sum() == 1
    _mt, mv = mark_missing_slots(t, v, '5min', protect=t[12:13])
    assert not np.isnan(mv).any()


def test_mark_missing_slots_from_a_window_start():
    # a gauge that sends only wet hours: dry from the window start (06:59:59) to the first wet hour,
    # which closes at 11:00. Marked from the window start, that hour has a marker before it and is
    # stored; marked from the first reading, it is the first stamp and is withheld (0.9.0-rc)
    t = dts('2026-11-23 10:59:59', '2026-11-23 15:59:59', '2026-11-23 16:59:59')
    v = np.array([0.5, 0.5, 0.5])
    kw = {'freq': '1h', 'round_to': '1min'}
    tt, _vv = _rs(*mark_missing_slots(t, v, '1h', round_to='1min'), **kw)
    assert dts('2026-11-23 10:00')[0] not in tt
    tt, vv = _rs(*mark_missing_slots(t, v, '1h', round_to='1min', start='2026-11-23T07:59:59'), **kw)
    check((tt, vv), ('2026-11-23 10:00', '2026-11-23 15:00', '2026-11-23 16:00'), [0.5, 0.5, 0.5])
    # a start later than the first reading changes nothing before that reading
    tt2, _ = _rs(*mark_missing_slots(t, v, '1h', round_to='1min', start='2026-11-23T12:00'), **kw)
    assert dts('2026-11-23 10:00')[0] not in tt2
