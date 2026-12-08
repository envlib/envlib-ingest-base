"""The interval evidence: monthly fit, the proposed start, the window report.

Synthetic stamps are built the way loggers produce them: on the clock grid of their interval,
with outages as missing stamps, and (for the failure cases) the real shapes seen at GDC: a 2020
clock offset of 150 s, an irregular 48-61-min era, and a comms patch where most readings of a
2.5-h stretch are lost.
"""

import pathlib
import tracemalloc

import numpy as np
import pytest

from envlib_ingest_base.intervals import (
    EVENT_SHARE_FLAG,
    current_interval,
    event_share,
    fit_report,
    mean_fit,
    monthly_fit,
    propose_start,
    subhourly_series,
)


def era(a, b, step_min, offset_s=0):
    t = np.arange(np.datetime64(a, 'm'), np.datetime64(b, 'm'), np.timedelta64(step_min, 'm'))
    return t.astype('datetime64[s]') + np.timedelta64(offset_s, 's')


def fracs(rows):
    return {r['month']: r['stored_frac'] for r in rows}


def test_clean_one_minute_rain_fits_five_minutes_from_its_first_month():
    t = era('2026-01-01', '2026-03-02', 1)  # past the end of February, so February is interior
    rows = monthly_fit(t, np.full(t.size, 0.1), statistic='sum', freq='5min')
    assert [r['month'] for r in rows] == ['2026-01', '2026-02', '2026-03']
    assert all(r['stored_frac'] == pytest.approx(1.0, abs=1e-3) for r in rows[:2])  # (March is a 1-day tail)
    assert rows[1]['modal_interval_s'] == 60
    assert rows[1]['on_grid_frac'] == 1.0
    assert rows[1]['straddled'] == 0
    # an interior month stores exactly what its covered time can hold (no off-by-one at month edges)
    assert rows[1]['stored'] == rows[1]['expected'] == 28 * 288
    assert propose_start(rows) == np.datetime64('2026-01-01')


def test_ten_minute_era_then_five_minute_era_starts_at_the_change():
    t = np.concatenate([era('2026-01-01', '2026-03-01', 10), era('2026-03-01', '2026-05-01', 5)])
    for statistic, old in (('sum', 0.0), ('point', 0.5)):
        rows = monthly_fit(t, np.full(t.size, 0.5), statistic=statistic, freq='5min')
        assert fracs(rows)['2026-01'] == pytest.approx(old)
        assert fracs(rows)['2026-04'] == pytest.approx(1.0, abs=1e-3)
        assert propose_start(rows) == np.datetime64('2026-03-01')
    rows = monthly_fit(t, np.full(t.size, 0.5), statistic='sum', freq='5min')
    assert rows[0]['straddled'] > 0  # the 10-min era is refused by the straddle rule, not by coverage


def test_comms_patch_inside_a_five_minute_era_does_not_move_the_start():
    # 2021-12-04 at Kanakanaia: a 2.5-h patch kept every third reading. The rejected run-time rule
    # ended the station's run there; the monthly measure barely notices it.
    t = era('2021-10-01', '2022-01-01', 5)
    patch = (t >= np.datetime64('2021-12-04T02:15')) & (t < np.datetime64('2021-12-04T04:40'))
    keep = ~patch | (np.cumsum(patch) % 3 == 0)
    t = t[keep]
    rows = monthly_fit(t, np.full(t.size, 1.0), statistic='point', freq='5min')
    assert fracs(rows)['2021-12'] > 0.99
    assert propose_start(rows) == np.datetime64('2021-10-01')


def test_clock_offset_era_is_seen_and_excluded():
    # early 2020 at Kanakanaia: 5-min stage stamped :02:30, :07:30, ... (150 s off the grid)
    t = np.concatenate([era('2020-01-01', '2020-03-01', 5, offset_s=150), era('2020-03-01', '2020-05-01', 5)])
    rows = monthly_fit(t, np.full(t.size, 1.0), statistic='point', freq='5min')
    assert rows[0]['on_grid_frac'] == 0.0
    assert rows[0]['stored_frac'] == 0.0
    assert propose_start(rows) == np.datetime64('2020-03-01')


def test_irregular_era_is_excluded():
    # March 2000: stamps every 48-61 min, off the clock grid
    rng = np.random.default_rng(1)
    gaps = rng.integers(48 * 60, 61 * 60, 2000).astype('timedelta64[s]')
    t_irr = np.datetime64('2000-01-01T00:00:17', 's') + np.cumsum(gaps)
    t_irr = t_irr[t_irr < np.datetime64('2000-03-01', 's')]
    t = np.concatenate([t_irr, era('2000-03-01', '2000-05-01', 5)])
    for statistic in ('sum', 'point'):
        rows = monthly_fit(t, np.full(t.size, 1.0), statistic=statistic, freq='5min')
        assert fracs(rows)['2000-01'] < 0.05
        assert propose_start(rows) == np.datetime64('2000-03-01')


def test_outage_is_neutral():
    # a 10-day outage inside a month, and a whole month with no readings at all
    t = era('2026-01-01', '2026-05-01', 5)
    out = ((t >= np.datetime64('2026-02-05')) & (t < np.datetime64('2026-02-15'))) | (
        (t >= np.datetime64('2026-03-01')) & (t < np.datetime64('2026-04-01'))
    )
    t = t[~out]
    rows = monthly_fit(t, np.full(t.size, 1.0), statistic='sum', freq='5min')
    assert [r['month'] for r in rows] == ['2026-01', '2026-02', '2026-04']
    assert fracs(rows)['2026-02'] == pytest.approx(1.0, abs=1e-3)
    assert propose_start(rows) == np.datetime64('2026-01-01')


def test_month_boundary_inside_an_outage():
    t = era('2026-01-01', '2026-03-01', 5)
    t = t[(t < np.datetime64('2026-01-31T20:00')) | (t >= np.datetime64('2026-02-01T04:00'))]
    rows = monthly_fit(t, np.full(t.size, 1.0), statistic='sum', freq='5min')
    assert all(r['stored_frac'] == pytest.approx(1.0, abs=2e-3) for r in rows)


def test_pre_1970():
    t = era('1969-11-01', '1970-02-01', 15)
    rows = monthly_fit(t, np.full(t.size, 1.0), statistic='point', freq='15min')
    assert [r['month'] for r in rows] == ['1969-11', '1969-12', '1970-01']
    assert all(r['stored_frac'] == pytest.approx(1.0) for r in rows)
    assert propose_start(rows) == np.datetime64('1969-11-01')


def _rows(*fs):
    return [{'month': f'2026-{i + 1:02d}', 'stored_frac': f} for i, f in enumerate(fs)]


def test_propose_start_tolerance_rules():
    assert propose_start(_rows(0.2, 0.95, 0.97, 0.99)) == np.datetime64('2026-02-01')
    # one weak month inside the run is tolerated, and the start moves past it
    assert propose_start(_rows(0.95, 0.7, 0.97, 0.99)) == np.datetime64('2026-01-01')
    # a weak month with nothing strong before it: the start stays after it
    assert propose_start(_rows(0.7, 0.97, 0.99)) == np.datetime64('2026-02-01')
    # two weak months in a row end the run
    assert propose_start(_rows(0.95, 0.7, 0.7, 0.99)) == np.datetime64('2026-04-01')
    # a month below the floor ends it
    assert propose_start(_rows(0.95, 0.3, 0.99)) == np.datetime64('2026-03-01')
    # neutral months are skipped
    assert propose_start(_rows(0.95, None, 0.99)) == np.datetime64('2026-01-01')
    # a weak latest month: nothing to propose
    assert propose_start(_rows(0.95, 0.99, 0.7)) is None
    assert propose_start([]) is None
    # the threshold is inclusive
    assert propose_start(_rows(0.9), threshold=0.9) == np.datetime64('2026-01-01')


def test_fit_report_and_too_little_to_judge():
    t = era('2026-01-01T00:00', '2026-01-03T00:00', 10)
    rep = fit_report(t, np.full(t.size, 1.0), statistic='sum', freq='5min')
    assert rep['stored_frac'] == 0.0
    assert rep['straddled'] > 0
    assert rep['modal_interval_s'] == 600
    rep = fit_report(t[:1], [1.0], statistic='sum', freq='5min')
    assert rep['n'] == 1
    assert rep['stored_frac'] is None


def test_current_interval():
    t = np.concatenate([era('2026-01-01', '2026-03-01', 10), era('2026-03-01', '2026-05-01', 1)])
    assert current_interval(t) == 60
    assert current_interval(t[:1]) is None


def test_subhourly_series_cuts_at_the_configured_start():
    t = era('2026-01-01T00:00', '2026-01-01T02:00', 5)
    tt, _vv = subhourly_series(t, np.full(t.size, 1.0), statistic='point', freq='5min', start='2026-01-01T01:00')
    assert tt[0] == np.datetime64('2026-01-01T01:00')
    assert tt.size == 12


def test_mean_is_judged_by_monthly_fit_only():
    # the assessment judges a mean by its own rule (0.12.0); the slot and straddle measures stay point/sum only
    assert monthly_fit([np.datetime64('2026-01-01')], [1.0], statistic='mean', freq='5min')[0]['stored_frac'] is None
    with pytest.raises(ValueError, match='statistic'):
        fit_report([np.datetime64('2026-01-01')] * 2, [1.0, 1.0], statistic='mean', freq='5min')
    with pytest.raises(ValueError, match='statistic'):
        subhourly_series([np.datetime64('2026-01-01')], [1.0], statistic='mean', freq='5min')


def _stamps(start, end, step_s, offset_s=0):
    return np.arange(np.datetime64(start, 's') + np.timedelta64(offset_s, 's'), np.datetime64(end, 's'),
                     np.timedelta64(step_s, 's')).astype('datetime64[us]')  # fmt: skip


def test_the_mean_fit_rule_is_logging_at_or_finer_than_the_interval_whatever_the_phase_or_losses():
    doctors_creek = _stamps('2026-11-01', '2026-11-03', 300, offset_s=72)  # 5-min flow at :x1:12, off the grid
    assert mean_fit(doctors_creek, '10min') == (True, 300.0)
    lossy = np.delete(doctors_creek, np.arange(3, doctors_creek.size, 7))  # drops one reading in seven
    assert mean_fit(lossy, '10min')[0] is True
    assert mean_fit(_stamps('2026-11-01', '2026-11-03', 600), '10min') == (True, 600.0)  # at the interval: fits
    assert mean_fit(_stamps('2026-11-01', '2026-11-03', 900), '10min') == (False, 900.0)
    assert mean_fit(doctors_creek[:1], '10min') == (None, None)
    # the point measure the assessment used before: the off-grid logger stores nothing
    off = monthly_fit(doctors_creek, np.ones(doctors_creek.size), statistic='point', freq='10min')
    assert off[0]['stored_frac'] == 0.0
    assert monthly_fit(doctors_creek, np.ones(doctors_creek.size), statistic='mean', freq='10min')[0][
        'stored_frac'] == 1.0  # fmt: skip


def test_a_mean_month_is_graded_by_its_days_and_days_without_a_reading_are_neutral():
    fine = _stamps('2026-07-01', '2026-09-01', 300)
    coarse = _stamps('2026-09-01', '2026-09-11', 900)  # ten coarse days at the start of September
    fine_rest = _stamps('2026-09-11', '2026-12-01', 300)
    t = np.concatenate([fine, coarse, fine_rest])
    rows = {r['month']: r for r in monthly_fit(t, np.ones(t.size), statistic='mean', freq='10min')}
    assert rows['2026-09']['expected'] == 30
    assert rows['2026-09']['stored_frac'] == pytest.approx(20 / 30)  # graded, not 0.0
    assert propose_start(list(rows.values())) == np.datetime64('2026-07-01')  # one weak month is tolerated
    # a month with no reading at all is neutral
    gap = np.concatenate([_stamps('2026-06-01', '2026-08-01', 300), _stamps('2026-09-01', '2026-10-01', 300)])
    rows_gap = monthly_fit(gap, np.ones(gap.size), statistic='mean', freq='10min')
    assert [r['month'] for r in rows_gap] == ['2026-06', '2026-07', '2026-09']
    assert propose_start(rows_gap) == np.datetime64('2026-06-01')
    # stray readings after an outage are judged by their long spacing: misfits, so the run ends (the cautious
    # direction, Mike 2026-12-08; code review mdc-gaps-code-1, finding 1)
    stray = np.array([np.datetime64(f'2026-09-{d:02d}T06:00', 'us') for d in (3, 9, 15, 21)])
    t2 = np.concatenate([_stamps('2026-06-01', '2026-09-01', 300), stray])
    rows2 = monthly_fit(t2, np.ones(t2.size), statistic='mean', freq='10min')
    assert [r['stored_frac'] for r in rows2] == [1.0, 1.0, 1.0, 0.0]
    assert propose_start(rows2) is None
    # a coarse logger is judged a misfit every day
    coarse = _stamps('2026-06-01', '2026-08-01', 1800)
    assert propose_start(monthly_fit(coarse, np.ones(coarse.size), statistic='mean', freq='10min')) is None


def test_a_day_is_judged_by_the_spacings_that_end_in_it():
    # 31 Oct 23:58, 1 Nov 00:05 (7 min later), 2 Nov 00:05 (a day later): 1 Nov fits, 2 Nov does not, and 31 Oct
    # (the first reading) has nothing to judge
    t = np.array(['2026-10-31T23:58', '2026-11-01T00:05', '2026-11-02T00:05'], dtype='datetime64[us]')
    rows = {r['month']: r for r in monthly_fit(t, np.ones(3), statistic='mean', freq='10min')}
    assert rows['2026-10']['stored_frac'] is None
    assert (rows['2026-11']['expected'], rows['2026-11']['stored']) == (2, 1)


@pytest.mark.parametrize('step_min', [1440, 10080])
def test_a_station_that_now_logs_daily_or_weekly_gets_no_start(step_min):
    # a day with one reading used to be neutral, so the start walked back to the old 5-min era (code review
    # mdc-gaps-code-1, finding 1, Sonnet): 7 daily readings would have stored 864 interpolated 10-min values
    t = np.concatenate([_stamps('2025-01-01', '2026-03-01', 300), _stamps('2026-03-01', '2026-12-01', step_min * 60)])
    assert propose_start(monthly_fit(t, np.ones(t.size), statistic='mean', freq='10min')) is None


def test_a_days_modal_spacing_matches_mean_fit_ties_included():
    # a day with as many 5-min as 15-min spacings: the tie goes to the smaller (as _modal_diff breaks it), so the day
    # fits a 10-min mean
    day = np.datetime64('2026-11-01T00:00', 'us')
    steps = np.r_[np.full(40, 300), np.full(40, 900)]
    t = day + np.cumsum(np.r_[0, steps]).astype('timedelta64[s]')
    assert mean_fit(t, '10min') == (True, 300.0)
    rows = monthly_fit(t, np.ones(t.size), statistic='mean', freq='10min')
    assert rows[0]['stored_frac'] == 1.0
    # and on irregular data, every day is judged by the modal of the spacings that end in it (the day's readings and
    # the one before its first), as mean_fit judges those stamps
    rng = np.random.default_rng(3)
    t = np.datetime64('2026-11-01', 'us') + np.sort(rng.choice(30 * 288, 3000, replace=False)).astype(
        'timedelta64[m]') * 5  # fmt: skip
    days = t.astype('int64') // 86_400_000_000
    want = []
    for d in np.unique(days[1:]):
        idx = np.flatnonzero(days == d)
        stamps = t[max(idx[0] - 1, 0) : idx[-1] + 1]  # with the reading before the day's first
        want.append(mean_fit(stamps, '10min')[0])
    got = monthly_fit(t, np.ones(t.size), statistic='mean', freq='10min')[0]
    assert (got['expected'], got['stored']) == (len(want), sum(want))


def test_event_share_separates_tips_from_slot_totals_whatever_the_clock_offset():
    hb = _stamps('2026-10-10', '2026-10-12', 3600)
    tips = np.array([np.datetime64('2026-10-10T05:12:07', 'us') + np.timedelta64(k * 977, 's') for k in range(20)])
    t = np.sort(np.concatenate([hb, tips]))
    v = np.where(np.isin(t, tips), 0.5, 0.0)
    assert event_share(t, v) > EVENT_SHARE_FLAG
    slot = _stamps('2026-10-10', '2026-10-12', 600, offset_s=72)  # a 10-min slot gauge whose clock runs 72 s late
    sv = np.where(np.arange(slot.size) % 5 == 0, 0.2, 0.0)
    assert event_share(slot, sv) == 0.0
    assert event_share(slot, np.zeros(slot.size)) is None  # a dry sample cannot be judged
    assert event_share(slot[:1], sv[:1]) is None


def _lossy_ten_minute_gauge():
    """GDC's Wharerata at Radio Track Rd, July-Sept 2023: the real stamps of a healthy 10-min rain
    gauge that lost about a quarter of its slots, in runs, through August (fixture; values are
    synthetic: every reading 0.1 mm, its own 10-min total)."""
    path = pathlib.Path(__file__).parent / 'data' / 'hilltop' / 'wharerata_rain_stamps_2023q3.npz'
    with np.load(path) as z:
        t = np.datetime64('2023-07-01T00:00', 'us') + z['minutes_since_2023_07_01'].astype('int64') * np.timedelta64(
            1, 'm'
        )
    return t, np.full(t.size, 0.1)


def test_subhourly_series_marks_left_out_slots_when_the_slot_is_known():
    # unmarked, a lossy stretch inflates the local median, so a reading after a lost slot is credited
    # it and 30-min intervals holding 2 of their 3 slots publish as complete (review hilltop-code-1,
    # Sonnet: 49 such intervals at Wharerata in August 2023); marked, none
    t, v = _lossy_ten_minute_gauge()

    def readings_per_interval(tt):
        aug = tt[(tt >= np.datetime64('2023-08-01')) & (tt < np.datetime64('2023-09-01'))]
        return {int(((t > a) & (t <= a + np.timedelta64(30, 'm'))).sum()) for a in aug}

    unmarked = subhourly_series(t, v, statistic='sum', freq='30min', start='2023-07-01')[0]
    marked = subhourly_series(t, v, statistic='sum', freq='30min', start='2023-07-01', slot='10min')[0]
    assert 2 in readings_per_interval(unmarked)
    assert readings_per_interval(marked) == {3}


def test_subhourly_series_refuses_every_other_slot_left_out():
    # documented limit: a 5-min gauge leaving out every other slot cannot be told from a 10-min
    # gauge by its stamps; it straddles unmarked, so no marker may vouch for it and it is refused
    t = era('2026-01-01T00:00', '2026-01-01T02:00', 10)
    v = np.full(t.size, 1.0)
    assert subhourly_series(t, v, statistic='sum', freq='5min', start='2026-01-01', slot='5min')[0].size == 0


def _truth_and_readings(eras):
    """1-min rain truth, and readings built as per-slot totals for the given (start, end, step) eras."""
    rng = np.random.default_rng(5)
    t1 = era(eras[0][0], eras[-1][1], 1).astype('datetime64[us]')
    r1 = np.where(rng.random(t1.size) < 0.3, rng.integers(1, 5, t1.size) * 0.1, 0.0)
    stamps = np.concatenate([era(a, b, step) for a, b, step in eras]).astype('datetime64[us]')
    vals = _rain_between(t1, r1, np.r_[stamps[:1] - np.timedelta64(eras[0][2], 'm'), stamps[:-1]], stamps)
    return (t1, r1), stamps, vals


def _rain_between(t1, r1, a, b):
    """The 1-min truth's rain in each (a, b]."""
    c = np.concatenate([[0.0], np.cumsum(r1)])
    return c[np.searchsorted(t1, b, side='right')] - c[np.searchsorted(t1, a, side='right')]


def test_a_start_month_holding_coarse_logging_stores_no_wrong_value():
    # review hilltop-code-1 (Fable): two days of 10-min logging, then 5-min. The month measures
    # ~0.94 and its start is proposed; built with slot='5min', markers used to vouch for the 10-min
    # totals and store 244 of them whole in 5-min intervals. Protected, they are refused.
    (t1, r1), st, sv = _truth_and_readings([('2026-03-01T00:10', '2026-03-03T00:01', 10),
                                            ('2026-03-03T00:05', '2026-04-15T00:01', 5)])  # fmt: skip
    rows = monthly_fit(st, sv, statistic='sum', freq='5min', slot='5min')
    start = propose_start(rows)
    assert start == np.datetime64('2026-03-01')
    tt, vv = subhourly_series(st, sv, statistic='sum', freq='5min', start=start, slot='5min')
    true = _rain_between(t1, r1, tt, tt + np.timedelta64(5, 'm'))
    np.testing.assert_allclose(vv, true, atol=1e-9)
    assert tt.size > 0.95 * ((np.datetime64('2026-04-15') - np.datetime64('2026-03-03')) / np.timedelta64(5, 'm'))


def test_monthly_fit_with_slot_does_not_count_left_out_slots_as_a_misfit():
    # review hilltop-code-1 (both arms): the lossy month measured 0.49 at 30 min and ended the
    # proposed start there; measured as the build feeds it, every month fits
    t, v = _lossy_ten_minute_gauge()
    marked = monthly_fit(t, v, statistic='sum', freq='30min', slot='10min')
    assert {r['month']: r['stored_frac'] for r in marked}['2023-08'] == pytest.approx(1.0, abs=1e-3)
    assert propose_start(marked) == np.datetime64('2023-07-01')


def test_point_duplicates_are_counted():
    t = era('2026-03-01', '2026-03-02', 5)
    t = np.sort(np.concatenate([t, t[100:101]]))
    rows = monthly_fit(t, np.ones(t.size), statistic='point', freq='5min')
    assert rows[0]['duplicates'] == 1


def test_round_to_is_applied_before_judging_the_fit():
    # jittered 1-min stamps (+-20 s): with the source's precision declared, every month fits;
    # without it, the jitter straddles 5-min boundaries
    t = era('2026-01-01', '2026-02-15', 1)
    rng = np.random.default_rng(0)
    j = t + rng.integers(-20, 21, t.size).astype('timedelta64[s]')
    v = np.full(t.size, 0.1)
    rounded = monthly_fit(j, v, statistic='sum', freq='5min', round_to='1min')
    assert all(r['stored_frac'] == pytest.approx(1.0, abs=1e-3) for r in rounded)
    assert monthly_fit(j, v, statistic='sum', freq='5min')[0]['stored_frac'] < 0.5
    clean = subhourly_series(t, v, statistic='sum', freq='5min', start='2026-01-01')[0]
    jittered = subhourly_series(j, v, statistic='sum', freq='5min', start='2026-01-01', round_to='1min')[0]
    assert np.array_equal(jittered, clean)
    rep = fit_report(j[:300], v[:300], statistic='sum', freq='5min', round_to='1min')
    assert rep['n'] == 300  # every reading of the window, the last included
    assert rep['stored_frac'] == pytest.approx(1.0)


def test_monthly_fit_works_one_month_at_a_time():
    # peak memory tracks one month, not the record (four months cost little more than one)
    def peak(months):
        t = era('2026-01-01', str(np.datetime64('2026-01-01') + np.timedelta64(30 * months, 'D')), 1)
        tracemalloc.start()
        monthly_fit(t, np.full(t.size, 0.1), statistic='sum', freq='5min', slot='1min')
        out = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        return out

    assert peak(4) < 2 * peak(1)


def test_subhourly_series_marks_from_the_window_start():
    # an update window opening 06:00 on a gauge that sends only wet totals: the first wet 5-min total
    # (closing 09:00) is the window's first reading; marked from the window start it keeps its interval
    t = era('2026-01-01T09:00', '2026-01-01T09:20', 5).astype('datetime64[us]')
    v = np.full(t.size, 0.5)
    kw = {'statistic': 'sum', 'freq': '5min', 'start': '2026-01-01', 'slot': '5min'}
    assert np.datetime64('2026-01-01T08:55') not in subhourly_series(t, v, **kw)[0]
    tt = subhourly_series(t, v, window_start='2026-01-01T06:00', **kw)[0]
    assert np.datetime64('2026-01-01T08:55') in tt


def test_a_point_outage_is_neutral():
    # a 10-day outage in 5-min stage: its instants are not expected, so the month still fits
    t = era('2026-01-01', '2026-03-01', 5)
    t = t[(t < np.datetime64('2026-02-05')) | (t >= np.datetime64('2026-02-15'))]
    rows = monthly_fit(t, np.ones(t.size), statistic='point', freq='5min')
    assert {r['month']: r['stored_frac'] for r in rows}['2026-02'] == pytest.approx(1.0, abs=1e-3)


@pytest.mark.parametrize(('coarse', 'fine', 'slot'), [(15, 5, '5min'), (60, 10, '10min'), (30, 5, '5min')])
def test_an_era_three_times_or_more_coarser_is_never_vouched_for(coarse, fine, slot):
    # review hilltop-code-2 (Fable): the guard dropped only the marker directly before a coarse
    # reading, so a 15-min total kept the marker 10 min before it and was stored as a 5-min value;
    # and the measure, fed the same way, scored the coarse months ~1.0 and proposed a start inside them
    (t1, r1), st, sv = _truth_and_readings([('2026-01-01T00:00', '2026-03-01T00:00', coarse),
                                            ('2026-03-01T00:00', '2026-04-01T00:00', fine)])  # fmt: skip
    st = st[1:] if st[0] == np.datetime64('2026-01-01T00:00') else st
    sv = sv[-st.size :]
    assert propose_start(monthly_fit(st, sv, statistic='sum', freq=slot, slot=slot)) == np.datetime64('2026-03-01')
    tt, vv = subhourly_series(st, sv, statistic='sum', freq=slot, start='2026-01-01', slot=slot)  # a wrong start
    step = np.timedelta64(int(slot[:-3]), 'm')
    np.testing.assert_allclose(vv, _rain_between(t1, r1, tt, tt + step), atol=1e-9)
    assert (tt < np.datetime64('2026-03-01')).sum() == 0


def test_a_coarser_era_that_fits_the_interval_is_kept_and_measured():
    # review hilltop-code-2 (Fable, finding 4): a 15-min era at a 15-min interval, with slot='5min'.
    # Vouched for by markers, each total was credited 5 minutes, refused by the coverage rule, and
    # dropped out of the measure, which then read 1.0 for a month the build mostly refused. Its
    # shortest spacing (15 min) exceeds the slot, so no marker vouches for it and it is kept.
    (t1, r1), st, sv = _truth_and_readings([('2026-03-01T00:00', '2026-03-26T00:00', 15),
                                            ('2026-03-26T00:00', '2026-04-01T00:00', 5)])  # fmt: skip
    tt, vv = subhourly_series(st, sv, statistic='sum', freq='15min', start='2026-03-01', slot='5min')
    early = tt < np.datetime64('2026-03-26')
    assert early.sum() > 0.95 * 25 * 96
    np.testing.assert_allclose(vv, _rain_between(t1, r1, tt, tt + np.timedelta64(15, 'm')), atol=1e-9)
    march = monthly_fit(st, sv, statistic='sum', freq='15min', slot='5min')[0]
    assert march['expected'] > 0.95 * 31 * 96  # the 15-min days are expected, not dropped from the measure
    assert march['stored_frac'] == pytest.approx(1.0, abs=1e-2)


def test_marking_judges_rounded_stamps():
    # review hilltop-code-2: round_to must reach the marking (Y11, Y12). Wharerata's real stamps
    # jittered by +-20 s: rounded, the build is the clean one (583 complete 30-min intervals in August);
    # with the marking unrounded, the jittered stamps sit off the grid and are never vouched for
    t, v = _lossy_ten_minute_gauge()
    rng = np.random.default_rng(2)
    j = t + rng.integers(-20, 21, t.size).astype('timedelta64[s]')
    kw = {'statistic': 'sum', 'freq': '30min', 'start': '2023-07-01', 'slot': '10min'}
    clean = subhourly_series(t, v, **kw)[0]
    jittered = subhourly_series(j, v, round_to='1min', **kw)[0]
    assert np.array_equal(jittered, clean)


def test_fit_report_feeds_the_window_as_the_build_does():
    # review hilltop-code-2 (Y8, Y9): fit_report must pass slot and window_start to the marking
    t = era('2026-01-01T09:00', '2026-01-01T09:20', 5).astype('datetime64[us]')
    v = np.full(t.size, 0.5)
    plain = fit_report(t, v, statistic='sum', freq='5min')
    marked = fit_report(t, v, statistic='sum', freq='5min', slot='5min', window_start='2026-01-01T06:00')
    assert marked['stored'] == plain['stored'] + 1  # the first reading's interval, kept once the window start is known
