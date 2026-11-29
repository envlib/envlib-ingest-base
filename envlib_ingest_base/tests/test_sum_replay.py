"""The replay property of the sum resampler: an hourly update cron reproduces a full rebuild.

Each run fetches a window that starts mid-interval and merges it with the real ``merge_dataset``.
Before the first-slot rule, a window's partial first interval overwrote the complete stored
total (OPEN_WORK "Rain: the first hour of every fetch window is stored truncated"); the property
is that, after the runs, the stored record equals a build from the whole record at once.
"""

import envlib
import numpy as np
import pytest
from cfdb import open_dataset

from envlib_ingest_base import build_local, mark_missing_slots, merge_dataset, resample

ENC = {'variable': 'precipitation', 'units': 'mm', 'precision': 1, 'min_value': 0, 'max_value': 1000}
STATIONS = {'R1': {'lon': 177.9, 'lat': -38.4, 'name': 'Rain one'}}


def _meta(freq):
    return envlib.Metadata(
        feature='atmosphere',
        variable='precipitation',
        method='sensor_recording',
        product_code=None,
        processing_level='raw',
        owner='gdc',
        aggregation_statistic='sum',
        frequency_interval=freq,
        utc_offset='+00:00',
        spatial_resolution='point',
        version='1',
        license='CC-BY-4.0',
        attribution='test',
    )


def _record():
    """Two days of 5-min per-slot totals with rain in most slots (so a cut slot is visible)."""
    t = np.arange(np.datetime64('2026-06-25T00:05'), np.datetime64('2026-06-27T00:05'), np.timedelta64(5, 'm'))
    rng = np.random.default_rng(7)
    return t.astype('datetime64[us]'), np.round(rng.integers(1, 9, t.size) * 0.1, 1)


def _stored(path):
    with open_dataset(str(path)) as ds:
        return np.asarray(ds['time'].data).astype('datetime64[us]'), np.asarray(ds['precipitation'].data)[0]


def test_hourly_windows_reproduce_the_full_build(tmp_path):
    t, v = _record()
    freq = '1h'
    full = tmp_path / 'full.cfdb'
    build_local(full, _meta(freq), STATIONS, {'R1': resample(t, v, statistic='sum', freq=freq)}, **ENC)
    ft, fv = _stored(full)

    # incremental: build from the first 6 h, then 30 hourly runs at :07, each fetching 6 h back
    inc = tmp_path / 'inc.cfdb'
    first = t <= np.datetime64('2026-06-25T06:00')
    build_local(inc, _meta(freq), STATIONS, {'R1': resample(t[first], v[first], statistic='sum', freq=freq)}, **ENC)
    for k in range(1, 31):
        now = np.datetime64('2026-06-25T06:07') + np.timedelta64(k, 'h')
        win = (t > now - np.timedelta64(6, 'h')) & (t <= now)  # the window starts at :07 — mid-interval
        series = {'R1': resample(t[win], v[win], statistic='sum', freq=freq)}
        with open_dataset(str(inc), flag='w') as ds:
            merge_dataset(ds, STATIONS, series, variable='precipitation')

    it, iv = _stored(inc)
    end = np.datetime64('2026-06-26T12:00')  # the last hour every run has fully covered
    f_sel = ft < end
    i_sel = it < end
    assert np.array_equal(ft[f_sel], it[i_sel])
    np.testing.assert_allclose(iv[i_sel], fv[f_sel], atol=1e-6)
    assert np.isfinite(fv[f_sel][1:]).all()  # every hour but the record's first is stored


def _ecan_feed(truth_t, truth_v, window_start, now, *, wet_only):
    """What ECan's rain endpoint returns for a window: hourly totals stamped at the hour's end
    (alternately HH:00:00 and HH-1:59:59), a PARTIAL total for the hour the window opens in, and,
    for a wet-only gauge, no record for a dry hour."""
    hour = np.timedelta64(1, 'h')
    sel = (truth_t > window_start) & (truth_t <= now)
    t, v = truth_t[sel], truth_v[sel].copy()
    first_end = (window_start.astype('datetime64[h]') + hour).astype('datetime64[us]')
    frac = float((first_end - window_start) / hour)
    v[t == first_end] = np.round(v[t == first_end] * frac, 1)  # the endpoint's partial first hour
    if wet_only:
        keep = v > 0
        t, v = t[keep], v[keep]
    jitter = np.where(np.arange(t.size) % 2 == 1, np.timedelta64(-1, 's'), np.timedelta64(0, 's'))
    return t + jitter, v


def _ecan_cycle(tmp_path, *, wet_only, days, dry=None):
    """Hourly 2-day runs at :10 with the 1-week sweep at 12 UTC, as raw/ingest.py runs them, with
    left-out hours marked from each window's start (raw/source.py)."""
    hour = np.timedelta64(1, 'h')
    end = np.datetime64('2026-10-01T01:00') + np.timedelta64(days, 'D')
    truth_t = np.arange(np.datetime64('2026-10-01T01:00'), end, hour).astype('datetime64[us]')
    rng = np.random.default_rng(11)
    wet = rng.random(truth_t.size) < 0.12
    if dry is not None:
        wet[(truth_t > np.datetime64(dry[0])) & (truth_t < np.datetime64(dry[1]))] = False  # a dry spell
    truth_v = np.where(wet, np.round(rng.integers(1, 40, truth_t.size) * 0.5, 1), 0.0)
    kw = {'statistic': 'sum', 'freq': '1h', 'gap_multiplier': 3.0, 'min_coverage': 0.75, 'round_to': '1min'}
    path = tmp_path / ('wet.cfdb' if wet_only else 'all.cfdb')
    now0 = np.datetime64('2026-10-02T00:10', 'us')
    t, v = _ecan_feed(truth_t, truth_v, now0 - 48 * hour, now0, wet_only=wet_only)
    start = now0 - 47 * hour  # raw/source.py: now - period + 1 h, never earlier than the true start
    t, v = mark_missing_slots(t, v, '1h', start=start, round_to='1min')
    build_local(path, _meta('1h'), STATIONS, {'R1': resample(t, v, **kw)}, **ENC)
    now = now0
    while now < (end - np.timedelta64(1, 'D')).astype('datetime64[us]'):
        now += hour
        period_h = 168 if now.astype(object).hour == 12 else 48
        t, v = _ecan_feed(truth_t, truth_v, now - period_h * hour, now, wet_only=wet_only)
        if t.size == 0:
            continue
        start = now - (period_h - 1) * hour
        t, v = mark_missing_slots(t, v, '1h', start=start, round_to='1min')
        series = {'R1': resample(t, v, **kw)}
        if series['R1'][0].size == 0:
            continue
        with open_dataset(str(path), flag='w') as ds:
            merge_dataset(ds, STATIONS, series, variable='precipitation')
    st, sv = _stored(path)
    true_by_hour = dict(zip((truth_t - hour).astype(str), truth_v, strict=True))
    return st, sv, true_by_hour, truth_t, truth_v


def test_ecan_cycle_stores_every_hour_correctly_for_an_ordinary_gauge(tmp_path):
    st, sv, truth, *_ = _ecan_cycle(tmp_path, wet_only=False, days=4)
    ok = np.isfinite(sv)
    for lab, val in zip(st[ok].astype(str), sv[ok], strict=True):
        assert val == pytest.approx(truth[lab], abs=1e-6), lab  # never a partial first hour
    assert ok[24:].mean() == 1.0  # after the first day, every hour is stored


def test_ecan_cycle_keeps_the_first_wet_hour_after_a_dry_spell(tmp_path):
    # a gauge that sends only wet hours (ECan 217810): before the window-start markers, the first
    # wet hour after a dry spell was the first reading of every window and was never stored
    # a 9-day dry spell: longer than the 1-week sweep, so without the markers the hour was lost
    st, sv, truth, truth_t, truth_v = _ecan_cycle(
        tmp_path, wet_only=True, days=13, dry=('2026-10-02T12:00', '2026-10-11T12:00')
    )
    stored = dict(zip(st.astype(str), sv, strict=True))
    wet_hours = [str(t - np.timedelta64(1, 'h')) for t, v in zip(truth_t, truth_v, strict=True)
                 if v > 0 and t > np.datetime64('2026-10-02T12:00') and t < np.datetime64('2026-10-13')]  # fmt: skip
    after_spell = min(h for h in wet_hours if h >= '2026-10-11T12')
    assert stored.get(after_spell) == pytest.approx(truth[after_spell])
    missing = [h for h in wet_hours if not np.isfinite(stored.get(h, np.nan))]
    assert missing == []
    for lab, val in stored.items():
        if np.isfinite(val):
            assert val == pytest.approx(truth[lab], abs=1e-6), lab


def test_replay_holds_with_min_coverage_zero(tmp_path):
    # min_coverage=0 used to bring back the truncated first hour (review hilltop-code-1)
    t, v = _record()
    kw = {'statistic': 'sum', 'freq': '1h', 'min_coverage': 0}
    full = tmp_path / 'full0.cfdb'
    build_local(full, _meta('1h'), STATIONS, {'R1': resample(t, v, **kw)}, **ENC)
    inc = tmp_path / 'inc0.cfdb'
    first = t <= np.datetime64('2026-06-25T06:00')
    build_local(inc, _meta('1h'), STATIONS, {'R1': resample(t[first], v[first], **kw)}, **ENC)
    for k in range(1, 31):
        now = np.datetime64('2026-06-25T06:07') + np.timedelta64(k, 'h')
        win = (t > now - np.timedelta64(6, 'h')) & (t <= now)
        with open_dataset(str(inc), flag='w') as ds:
            merge_dataset(ds, STATIONS, {'R1': resample(t[win], v[win], **kw)}, variable='precipitation')
    ft, fv = _stored(full)
    it, iv = _stored(inc)
    end = np.datetime64('2026-06-26T12:00')
    np.testing.assert_allclose(iv[it < end][1:], fv[ft < end][1:], atol=1e-6)
