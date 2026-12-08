"""The event sum: tipping buckets that log each tip as it happens, with a heartbeat 0 while they run (MDC's rain).

Logs are built the way MDC's are: tips of 0.5 mm at arbitrary seconds, a 0 every hour (some stamped late), outages
with no reading at all. Plan mdc-gaps-plan-1, step 1.
"""

import types

import numpy as np
import pytest
from cfdb import open_dataset

from envlib_ingest_base import runner
from envlib_ingest_base.quality import interval_worst_code
from envlib_ingest_base.resample import resample

D = '2026-10-10T'


def _log(*rows):
    """(stamp, value[, code]) rows -> times, values, codes (code 600 when not given)."""
    t = np.array([np.datetime64(D + r[0], 'us') for r in rows])
    v = np.array([r[1] for r in rows], 'float64')
    q = np.array([r[2] if len(r) == 3 else 600.0 for r in rows], 'float64')  # (stamp, value[, code])
    return t, v, q


def _ev(t, v, **kw):
    kw.setdefault('max_gap', '2h')
    tt, vv = resample(t, v, statistic='sum', freq='1h', events=True, **kw)
    return {str(x)[11:16]: float(y) for x, y in zip(tt, vv, strict=True)}


def test_hour_totals_are_their_tips_and_a_dry_hour_with_heartbeats_is_zero():
    t, v, _q = _log(('00:00:00', 0), ('01:00:00', 0), ('01:12:07', 0.5), ('01:47:33', 0.5), ('02:00:00', 0),
                    ('03:00:00', 0), ('03:59:59', 0.5), ('04:00:00', 0), ('05:00:00', 0), ('06:00:00', 0))  # fmt: skip
    # the first stamp (00:00) closes the hour before it, which is never output; 00:00-01:00 is alive and dry
    assert _ev(t, v) == {'00:00': 0.0, '01:00': 1.0, '02:00': 0.0, '03:00': 0.5, '04:00': 0.0, '05:00': 0.0}


def test_late_heartbeats_still_keep_their_hours():
    # MDC's hourly heartbeats run late (10:10, 11:15): spacings of 70 and 65 min are a live logger
    t, v, _q = _log(('08:00:00', 0), ('09:00:00', 0), ('10:10:00', 0), ('11:15:00', 0), ('12:00:00', 0),
                    ('13:00:00', 0))  # fmt: skip
    assert _ev(t, v) == {f'{h:02d}:00': 0.0 for h in range(8, 13)}


def test_a_silence_over_max_gap_is_an_outage_and_one_at_max_gap_is_not():
    over = _log(('00:00:00', 0), ('01:00:00', 0), ('03:30:00', 0), ('04:00:00', 0), ('05:00:00', 0))
    # 01:00 -> 03:30 is 150 min: 01-02 and 02-03 absent; 03-04 is alive 30 min only (< 75 %)
    assert _ev(over[0], over[1]) == {'00:00': 0.0, '04:00': 0.0}
    at = _log(('00:00:00', 0), ('01:00:00', 0), ('03:00:00', 0), ('04:00:00', 0))
    assert _ev(at[0], at[1]) == {'00:00': 0.0, '01:00': 0.0, '02:00': 0.0, '03:00': 0.0}


def test_the_hour_holding_the_first_stamp_is_never_output():
    # alive 55 min of 00:00-01:00 (>= 75 %), but its start is unknown: the series begins inside it
    t, v, _q = _log(('00:05:00', 0.5), ('00:15:00', 0), ('00:30:00', 0), ('00:45:00', 0), ('01:00:00', 0),
                    ('01:15:00', 0), ('01:30:00', 0), ('01:45:00', 0), ('02:00:00', 0))  # fmt: skip
    assert _ev(t, v) == {'01:00': 0.0}


def test_a_tip_on_the_boundary_belongs_to_the_hour_it_ends():
    t, v, _q = _log(('00:00:00', 0), ('01:00:00', 0), ('02:00:00', 0.5), ('02:30:00', 0), ('03:00:00', 0))
    assert _ev(t, v) == {'00:00': 0.0, '01:00': 0.5, '02:00': 0.0}


def test_a_tip_sharing_its_stamp_with_a_heartbeat_or_served_twice_counts_once_whole():
    t, v, _q = _log(('00:00:00', 0), ('01:00:00', 0), ('01:30:00', 0.5), ('01:30:00', 0.5), ('02:00:00', 0),
                    ('02:00:00', 0.5), ('03:00:00', 0))  # fmt: skip
    assert _ev(t, v) == {'00:00': 0.0, '01:00': 1.0, '02:00': 0.0}


def test_refusals():
    t, v, _q = _log(('00:00:00', 0), ('01:00:00', 0), ('02:00:00', 0))
    with pytest.raises(ValueError, match='max_gap'):
        resample(t, v, statistic='sum', freq='1h', events=True)
    with pytest.raises(ValueError, match='events=True'):
        resample(t, v, statistic='mean', freq='1h', events=True, max_gap='2h')
    with pytest.raises(ValueError, match='markers'):
        resample(t, np.array([0.0, np.nan, 0.0]), statistic='sum', freq='1h', events=True, max_gap='2h')


def _storm():
    """Two days of hourly heartbeats (a few late) with a storm of tips at arbitrary seconds."""
    rng = np.random.default_rng(7)
    hb = np.arange(np.datetime64(D + '00:00', 'us'), np.datetime64(D + '00:00', 'us') + np.timedelta64(48, 'h'),
                   np.timedelta64(1, 'h'))  # fmt: skip
    hb = hb + np.where(rng.random(hb.size) < 0.1, np.timedelta64(10, 'm'), np.timedelta64(0, 'm'))
    tips = np.datetime64(D + '05:00', 'us') + np.sort(rng.integers(0, 14 * 3600, 160)).astype('timedelta64[s]')
    t = np.concatenate([hb, tips.astype('datetime64[us]')])
    v = np.concatenate([np.zeros(hb.size), np.full(tips.size, 0.5)])
    o = np.argsort(t, kind='stable')
    return t[o], v[o], tips


def test_the_slot_sum_loses_wet_hours_that_the_event_sum_keeps():
    t, v, tips = _storm()
    et, ev = resample(t, v, statistic='sum', freq='1h', events=True, max_gap='2h')
    st, _sv = resample(t, v, statistic='sum', freq='1h')
    wet = set(((tips.astype('datetime64[us]').astype('int64') - 1) // 3_600_000_000).tolist())
    ev_wet = {int(x) // 3_600_000_000 for x, y in zip(et.astype('int64'), ev, strict=True) if y > 0}
    st_wet = {int(x) // 3_600_000_000 for x in st.astype('int64')} & wet
    assert ev_wet == wet  # every wet hour kept
    assert ev.sum() == pytest.approx(0.5 * np.unique(tips).size)  # every tip counted once
    assert len(st_wet) < len(wet)  # the reason the mode exists: the slot sum's gap rule drops wet hours


def test_a_bridged_hour_takes_the_codes_of_the_readings_around_it():
    t, v, q = _log(('00:00:00', 0, 600), ('00:30:00', 0, 400), ('02:10:00', 0, 600), ('03:00:00', 0, 600))
    lt, _lv = resample(t, v, statistic='sum', freq='1h', events=True, max_gap='2h')
    hours = [str(x)[11:16] for x in lt]
    assert hours == ['00:00', '01:00', '02:00']  # 01:00-02:00 holds no reading: alive, so 0.0
    codes = interval_worst_code(t, q, lt, '1h', statistic='sum', events=True, max_gap='2h')
    assert codes.tolist() == [400.0, 400.0, 400.0]
    plain = interval_worst_code(t, q, lt, '1h', statistic='sum')
    assert np.isnan(plain[1])  # the slot rule has no reading for it (the review's 1,137 hours)
    with pytest.raises(ValueError, match='events=True'):
        interval_worst_code(t, q, lt, '1h', statistic='sum', events=True)


# --- the runner --------------------------------------------------------------------------------------------------

T0 = np.datetime64('2026-10-01T00:00', 'us')
T1 = np.datetime64('2026-10-20T12:00', 'us')


def _meta(stat, freq):
    return {'feature': 'atmosphere', 'variable': 'precipitation', 'method': 'sensor_recording', 'product_code': None,
            'processing_level': 'preliminary', 'owner': 'test', 'aggregation_statistic': stat,
            'frequency_interval': freq, 'utc_offset': '+00:00', 'spatial_resolution': 'point', 'version': '1',
            'license': 'CC-BY-4.0', 'attribution': 'Test'}  # fmt: skip


def _rain_ds(freq='1h', key='rain-1h', stations=None):
    return {'series': 'rain', 'metadata': _meta('sum', freq), 'variable': 'precipitation', 'units': 'mm',
            'standard_name': None, 'encoding': {'precision': 1, 'min_value': 0, 'max_value': 1000},
            'member_key': key, 'stations': stations, 'quality_code': True}  # fmt: skip


def make_config(**over):
    cfg = types.SimpleNamespace(
        SERIES={'rain': {'statistic': 'sum', 'logging': 'events', 'max_gap': '2h'}},
        DATASETS={'rain-1h': _rain_ds()}, SLOTS={},
        UPDATE_HOURS=6, DEEP_DAYS=7, DEEP_UTC_HOUR=12, LEAD_HOURS=2, HORIZON_MARGIN_HOURS=24, LOCK_LEASE=None,
    )  # fmt: skip
    for k, v in over.items():
        setattr(cfg, k, v)
    return cfg


def _event_record(seed, outage=None):
    """Hourly heartbeats (10 % late by 10 min), tips in storms at arbitrary seconds, codes 0/600, an outage."""
    rng = np.random.default_rng(seed)
    hb = np.arange(T0, T1, np.timedelta64(1, 'h'))
    hb = hb + np.where(rng.random(hb.size) < 0.1, np.timedelta64(10, 'm'), np.timedelta64(0, 'm'))
    starts = T0 + rng.integers(0, int((T1 - T0) / np.timedelta64(1, 's')) - 86400, 9).astype('timedelta64[s]')
    tips = np.concatenate([s + np.sort(rng.integers(0, 10 * 3600, 60)).astype('timedelta64[s]') for s in starts])
    t = np.concatenate([hb, tips.astype('datetime64[us]')])
    v = np.concatenate([np.zeros(hb.size), np.full(tips.size, 0.5)])
    if outage is not None:
        keep = (t < outage[0]) | (t >= outage[1])
        t, v = t[keep], v[keep]
    t, idx = np.unique(t, return_index=True)
    v = v[idx]
    q = np.where((np.arange(t.size) // 200) % 3 == 0, 0.0, 600.0)
    return t, v, q


class EventAdapter:
    def __init__(self):
        outage = (np.datetime64('2026-10-12T03:20', 'us'), np.datetime64('2026-10-12T09:00', 'us'))
        self.data = {('rain', 'R'): _event_record(1), ('rain', 'S'): _event_record(2, outage)}
        self.now = T1

    def stations(self, _key):
        return {'R': {'lon': 174.0, 'lat': -41.5, 'name': 'R'}, 'S': {'lon': 173.9, 'lat': -41.6, 'name': 'S'}}

    def fetch(self, key, ref, start, end):
        t, v, q = self.data[(key, ref)]
        sel = (t >= np.datetime64(start, 'us')) & (t <= np.datetime64(end, 'us')) & (t <= self.now)
        return t[sel], v[sel], q[sel]

    def check(self, _key, _refs):
        return {}

    def record(self, key, ref, start=None, end=None):
        t, v, q = self.data[(key, ref)]
        sel = t <= self.now
        if start is not None:
            sel &= t >= np.datetime64(start, 'us')
        if end is not None:
            sel &= t <= np.datetime64(end, 'us')
        return t[sel], v[sel], q[sel]


def _read(path, var='precipitation'):
    with open_dataset(path) as ds:
        return (np.asarray(ds['time'].data).astype('datetime64[us]'), [str(x) for x in ds['station_ref'].data],
                np.asarray(ds[var].data, 'float64'), np.asarray(ds['quality_code'].data, 'float64'))  # fmt: skip


def test_hourly_updates_of_an_event_series_reproduce_a_single_build(tmp_path):
    config, adapter = make_config(), EventAdapter()
    pub = runner.LocalPublisher(tmp_path / 'live')
    created = np.datetime64('2026-10-11T03:17', 'us')
    adapter.now = created
    runner.create(config, adapter, pub, 'rain-1h', now=created)
    for k in range(40):  # crosses 12 UTC twice (deep sweeps) and the outage at S
        adapter.now = created + np.timedelta64(43, 'm') + k * np.timedelta64(1, 'h')
        assert runner.update(config, adapter, pub, now=adapter.now) == []
    cfg = config.DATASETS['rain-1h']
    start_pub = runner._floor_hour(created) - np.timedelta64(7 * 24, 'h')
    raw_start = start_pub - np.timedelta64(2, 'h')
    series = {}
    for ref in ('R', 'S'):
        t, v, q = adapter.fetch('rain', ref, raw_start, adapter.now)
        series[ref] = runner._trim(runner.dataset_values(config, cfg, ref, t, v, q, window_start=raw_start), start_pub)
    ref_pub = runner.LocalPublisher(tmp_path / 'single')
    ref_pub.create(cfg, adapter.stations('rain'), series)
    t1, r1, v1, q1 = _read(pub.path(cfg))
    t2, r2, v2, q2 = _read(ref_pub.path(cfg))
    assert r1 == r2
    assert np.array_equal(t1, t2)
    assert np.array_equal(v1, v2, equal_nan=True)
    assert np.array_equal(q1, q2, equal_nan=True)
    stored = np.isfinite(v1)
    assert stored.sum() > 0
    assert not np.isnan(q1[stored]).any()  # every stored value has a code, bridged dry hours included
    assert (v1[stored] > 0).any()
    # S's outage (03:20 to 09:00) is absent, not 0 mm
    s = r1.index('S')
    gap = (t1 >= np.datetime64('2026-10-12T04:00')) & (t1 < np.datetime64('2026-10-12T08:00'))
    assert np.isnan(v1[s, gap]).all()  # (point, time)


def test_the_runner_drops_the_still_filling_last_hour():
    config = make_config()
    cfg = config.DATASETS['rain-1h']
    t, v, q = _log(('00:00:00', 0), ('00:15:00', 0), ('00:30:00', 0), ('00:45:00', 0), ('01:00:00', 0),
                   ('01:15:00', 0), ('01:30:00', 0), ('01:45:00', 0.5))  # fmt: skip
    eng = _ev(t, v)
    assert '01:00' in eng  # alive 45 of 60 min: the engine alone emits the newest hour
    vals = runner.dataset_values(config, cfg, 'R', t, v, q)
    assert [str(x)[11:16] for x in vals[0]] == ['00:00']  # 01:00-02:00 ends after the last reading


def test_the_series_max_gap_reaches_the_sum_and_the_codes():
    # every other test uses 2 h; at 1 h a 90-min silence is an outage (code review mdc-gaps-code-1, finding 7)
    config = make_config(SERIES={'rain': {'statistic': 'sum', 'logging': 'events', 'max_gap': '1h'}}, LEAD_HOURS=1)
    cfg = config.DATASETS['rain-1h']
    t, v, q = _log(('00:00:00', 0, 600), ('01:00:00', 0, 600), ('01:45:00', 0, 400), ('03:15:00', 0, 600),
                   ('04:00:00', 0, 600), ('05:00:00', 0, 600))  # fmt: skip
    times, values, extras = runner.dataset_values(config, cfg, 'R', t, v, q)
    # 01:45-03:15 is 90 min > 1 h, an outage: 01:00 is alive 45 min (kept), 02:00 not at all, 03:00 45 min (kept)
    assert [str(x)[11:16] for x in times] == ['00:00', '01:00', '03:00', '04:00']
    assert values.tolist() == [0.0, 0.0, 0.0, 0.0]
    # the 400 counts where its alive segment reaches (01:00), never across the outage into 03:00 (a gap judged by
    # the local median, about 3 h here, would carry it there)
    assert extras['quality_code'].tolist() == [600.0, 400.0, 600.0, 600.0]
    two = make_config()  # 2 h: the 90-min silence is alive, so 02:00 is kept too
    assert [str(x)[11:16] for x in runner.dataset_values(two, two.DATASETS['rain-1h'], 'R', t, v, q)[0]] == [
        '00:00', '01:00', '02:00', '03:00', '04:00']  # fmt: skip


def test_an_event_series_honours_quality_code_false():
    config = make_config()
    cfg = dict(config.DATASETS['rain-1h'], quality_code=False)
    t, v, q = _log(('00:00:00', 0), ('01:00:00', 0), ('02:00:00', 0.5), ('03:00:00', 0))
    vals = runner.dataset_values(config, cfg, 'R', t, v, q)
    assert len(vals) == 2  # times, values: no codes


def test_an_event_series_has_no_fit_alarm():
    config = make_config()
    t, v, _q = _storm()
    assert runner.fit_alarm(config, config.DATASETS['rain-1h'], 'R', t, v, None) is None


@pytest.mark.parametrize(
    ('series', 'over', 'match'),
    [
        ({'statistic': 'mean', 'logging': 'events', 'max_gap': '2h'}, {}, 'statistic'),
        ({'statistic': 'sum', 'logging': 'events'}, {}, 'needs max_gap'),
        ({'statistic': 'sum', 'logging': 'events', 'max_gap': '3h'}, {}, 'LEAD_HOURS'),
        ({'statistic': 'sum', 'logging': 'events', 'max_gap': '2h'}, {'SLOTS': {'rain': {'R': 60}}}, 'SLOTS'),
        ({'statistic': 'sum', 'logging': 'events', 'max_gap': '2h'},
         {'DATASETS': {'rain-1h': _rain_ds(), 'rain-10min': _rain_ds('10min', 'rain-10min', {'R': {}})}},
         'subhourly'),
        ({'statistic': 'sum', 'logging': 'tips'}, {}, 'not one of'),
        ({'statistic': 'sum', 'loging': 'events', 'max_gap': '2h'}, {}, "max_gap belongs to logging 'events'"),
    ],
)
def test_an_event_series_refuses_what_it_cannot_sum(series, over, match):
    config = make_config(SERIES={'rain': series}, **over)
    with pytest.raises(ValueError, match=match):
        runner.validate_config(config)
    with pytest.raises(ValueError, match=match):
        runner.check(config, EventAdapter())
    t, v, q = _log(('00:00:00', 0), ('01:00:00', 0), ('02:00:00', 0))
    with pytest.raises(ValueError, match=match):
        runner.dataset_values(config, config.DATASETS['rain-1h'], 'R', t, v, q)


def test_main_refuses_a_bad_event_series_before_any_request_and_reports_it(tmp_path, monkeypatch):
    toml = tmp_path / 'member.toml'
    toml.write_text('[member]\n')
    monkeypatch.setenv('ENVLIB_MEMBER_TOML', str(toml))
    monkeypatch.setattr(runner.sentry_sdk, 'init', lambda **_k: None)
    reported = []
    monkeypatch.setattr(runner.sentry_sdk, 'capture_exception', reported.append)
    made = []
    config = make_config(MEMBER_TOML=str(toml), SERIES={'rain': {'statistic': 'sum', 'logging': 'events'}})
    with pytest.raises(ValueError, match='needs max_gap'):
        runner.main(config, lambda: made.append(1), ['update'])
    assert made == []  # refused before the adapter (and its first request) exists
    assert len(reported) == 1


def test_a_slot_series_is_unchanged_by_the_event_mode():
    config = make_config(SERIES={'rain': {'statistic': 'sum'}}, SLOTS={'rain': {'R': 3600}})
    runner.validate_config(config)
    t, v, q = _log(('00:00:00', 0), ('01:00:00', 1.0), ('02:00:00', 0.5), ('03:00:00', 0))
    vals = runner.dataset_values(config, config.DATASETS['rain-1h'], 'R', t, v, q)
    assert vals[1].tolist() == [1.0, 0.5, 0.0]
