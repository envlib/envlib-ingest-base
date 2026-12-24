"""Council-made totals inside an event logger's record, and event rain at subhourly intervals (0.13.0).

A council fills an outage in a tipping bucket's record with totals: one reading carrying an hour's or a quarter's rain
(MDC's code-300 stretches, review mdc-gaps-plan-1 finding 2). The event sum places a reading at its stamp, so a
total stamped just after an interval boundary, with live readings after it, was stored whole in one short interval
(review wcrc-names-plan-1, finding 2). From 0.13.0 a positive reading that ends a silence longer than ``max_gap`` makes
its interval missing. A total written among live heartbeat readings has no silence to give it away (a documented
limit, asserted below as it behaves).

The records are a real day of Environment Southland's Hamilton Burn gauge (0.5 mm tips at arbitrary seconds, a 0
every 5 min), with a stretch of its readings replaced by council-made totals, code 300, as MDC's appear.
"""

import pathlib
import types

import numpy as np
import pytest

from envlib_ingest_base import hilltop_council, runner
from envlib_ingest_base.resample import resample

DATA = pathlib.Path(__file__).parent / 'data' / 'hilltop' / 'es_hamilton_burn_rain_2026-12-09.npz'
DAY = '2026-12-09T'


def _es_day():
    with np.load(DATA) as z:
        return z['t'].astype('datetime64[us]'), z['v'].astype('float64'), z['q'].astype('float64')


def _at(hms):
    return np.datetime64(DAY + hms, 'us')


def _plant(lo, hi, totals, *, keep_heartbeats=False):
    """The real day with its readings in ``(lo, hi]`` replaced by ``totals`` ((stamp, mm) pairs, code 300). With
    ``keep_heartbeats`` only the tips go (the zeros stay), and the totals are added among them."""
    t, v, q = _es_day()
    inside = (t > _at(lo)) & (t <= _at(hi))
    drop = inside & (v > 0) if keep_heartbeats else inside
    t, v, q = t[~drop], v[~drop], q[~drop]
    pt = np.array([_at(s) for s, _mm in totals])
    t = np.concatenate([t, pt])
    v = np.concatenate([v, [mm for _s, mm in totals]])
    q = np.concatenate([q, np.full(pt.size, 300.0)])
    o = np.argsort(t, kind='stable')
    return t[o], v[o], q[o], pt


def _meta(freq):
    return {'feature': 'atmosphere', 'variable': 'precipitation', 'method': 'sensor_recording', 'product_code': None,
            'processing_level': 'preliminary', 'owner': 'test', 'aggregation_statistic': 'sum',
            'frequency_interval': freq, 'utc_offset': '+00:00', 'spatial_resolution': 'point', 'version': '1',
            'license': 'CC-BY-4.0', 'attribution': 'Test'}  # fmt: skip


def _ds(freq, key, stations=None, **extra):
    return {'series': 'rain', 'metadata': _meta(freq), 'variable': 'precipitation', 'units': 'mm',
            'standard_name': None, 'encoding': {'precision': 1, 'min_value': 0, 'max_value': 1000},
            'member_key': key, 'stations': stations, 'quality_code': True, **extra}  # fmt: skip


def make_config(**over):
    cfg = types.SimpleNamespace(
        SERIES={'rain': {'statistic': 'sum', 'logging': 'events', 'max_gap': '3h'}},
        DATASETS={'rain-1h': _ds('1h', 'rain-1h'),
                  'rain-10min': _ds('10min', 'rain-10min', {'R': {}}, max_gap='10min')},
        SLOTS={}, UPDATE_HOURS=6, DEEP_DAYS=7, DEEP_UTC_HOUR=12, LEAD_HOURS=3, HORIZON_MARGIN_HOURS=24,
        LOCK_LEASE=None,
    )  # fmt: skip
    for k, v in over.items():
        setattr(cfg, k, v)
    return cfg


def _stored(config, name, t, v, q):
    vals = runner.dataset_values(config, config.DATASETS[name], 'R', t, v, q)
    return {} if vals is None else dict(zip(vals[0].tolist(), vals[1].tolist(), strict=True))


def _holding(stamps, freq):
    """The right-closed interval labels that hold each stamp."""
    f_us = int(freq) * 60_000_000
    return {np.datetime64((int(s.astype('int64')) - 1) // f_us * f_us, 'us').item() for s in stamps}


# shapes of council-made totals, each replacing the readings of a stretch of the wet day (11:00-18:00 UTC is wet)
SHAPES = {
    'hourly total on the hour': ('11:00:00', '12:00:00', [('12:00:00', 7.0)]),
    'hourly total 1 s after the hour': ('11:00:00', '12:00:01', [('12:00:01', 7.0)]),
    'hourly total 2 min 30 s after the hour': ('11:00:00', '12:02:30', [('12:02:30', 7.0)]),
    'three hourly totals at hh:01': ('11:00:00', '14:01:00', [('12:01:00', 6.0), ('13:01:00', 5.5),
                                                              ('14:01:00', 4.0)]),
    'eight 15-min totals at :01, :16, :31, :46': ('11:00:00', '13:01:00', [
        (f'{11 + (k + 1) // 4:02d}:{(15 * ((k + 1) % 4) + 1):02d}:00', 1.5) for k in range(8)]),
    'a 7-h total after a 7-h silence': ('05:00:00', '12:01:00', [('12:01:00', 12.5)]),
}


@pytest.mark.parametrize('shape', list(SHAPES))
def test_no_council_made_total_is_stored_at_10_min(shape):
    config = make_config()
    lo, hi, totals = SHAPES[shape]
    t, v, q, pt = _plant(lo, hi, totals)
    stored = _stored(config, 'rain-10min', t, v, q)
    assert stored  # the rest of the day is stored
    assert not (_holding(pt, 10) & set(stored)), f'{shape}: an interval holding a planted total was stored'


def test_a_long_silence_ends_with_a_missing_hour_at_hourly_too():
    # a 7-h total stamped 12:01 after a 7-h silence was stored whole in 12:00-13:00 (the hour after it is alive)
    config = make_config()
    t, v, q, pt = _plant(*SHAPES['a 7-h total after a 7-h silence'])
    stored = _stored(config, 'rain-1h', t, v, q)
    assert stored
    assert not (_holding(pt, 60) & set(stored))


def test_an_hourly_total_after_an_hours_silence_is_still_kept_at_hourly():
    # the limit at hourly: a silence shorter than the series' max_gap (3 h) is a live logger, so the total stays,
    # in the hour its stamp falls in (README, "Event-logged rain")
    config = make_config()
    t, v, q, pt = _plant(*SHAPES['hourly total 1 s after the hour'])
    stored = _stored(config, 'rain-1h', t, v, q)
    assert _holding(pt, 60) <= set(stored)


def test_a_total_written_among_live_heartbeats_is_stored_whole_a_documented_limit():
    # no silence gives it away: the tips go, the heartbeat zeros stay, and the total sits among them
    config = make_config()
    t, v, q, pt = _plant('11:00:00', '12:00:00', [('11:50:00', 7.0)], keep_heartbeats=True)
    stored = _stored(config, 'rain-10min', t, v, q)
    (label,) = _holding(pt, 10)
    assert stored[label] == 7.0


def test_the_unplanted_day_at_10_min_adds_up_to_its_hours():
    config = make_config()
    t, v, q = _es_day()
    ten = _stored(config, 'rain-10min', t, v, q)
    hour = _stored(config, 'rain-1h', t, v, q)
    # 59.0 mm in the day; the last hour ends after the last reading (23:55), so its 0.5 mm is not stored
    assert sum(hour.values()) == pytest.approx(58.5)
    sums = {}
    for k, x in ten.items():
        h = np.datetime64(k, 'h').astype('datetime64[us]').item()
        sums.setdefault(h, []).append(x)
    full = {h: sum(xs) for h, xs in sums.items() if len(xs) == 6}
    assert len(full) >= 22
    assert all(full[h] == pytest.approx(hour[h]) for h in full)


def test_the_engine_alone_leaves_out_an_interval_a_positive_reading_ends_a_dead_silence_in():
    t = np.array([_at(s) for s in ('10:00:00', '10:05:00', '10:10:00', '11:20:01', '11:25:00', '11:30:00',
                                   '11:35:00', '11:40:00', '11:45:00')])  # fmt: skip
    v = np.array([0, 0, 0, 3.5, 0, 0, 0, 0, 0], 'float64')
    tt, vv = resample(t, v, statistic='sum', freq='10min', events=True, max_gap='10min')
    out = dict(zip((str(x)[11:16] for x in tt), vv.tolist(), strict=True))
    assert '11:20' not in out  # 70 min of silence end at 11:20:01: the 3.5 mm cannot be placed
    assert out == {'10:00': 0.0, '11:30': 0.0}
    # a zero after the same silence is a logger coming back: its interval is judged by coverage alone
    v0 = v.copy()
    v0[3] = 0.0
    tt0, _vv0 = resample(t, v0, statistic='sum', freq='10min', events=True, max_gap='10min')
    assert '11:20' in [str(x)[11:16] for x in tt0]


def test_the_10_min_alarm_fires_when_the_heartbeat_no_longer_fits():
    config = make_config()
    cfg = config.DATASETS['rain-10min']
    t, v, _q = _es_day()
    assert runner.fit_alarm(config, cfg, 'R', t, v, t[0]) is None  # a 0 every 5 min: every live interval kept
    hourly = (v > 0) | (t.astype('datetime64[m]').astype('int64') % 60 == 0)  # the zeros thinned to one an hour
    msg = runner.fit_alarm(config, cfg, 'R', t[hourly], v[hourly], t[0])
    assert msg is not None and 'heartbeat' in msg
    assert runner.fit_alarm(config, config.DATASETS['rain-1h'], 'R', t[hourly], v[hourly], t[0]) is None


class _Gauges:
    """Two dry event gauges serving their heartbeats, ``self.t[ref]``."""

    def __init__(self, **t):
        self.t = t

    def stations(self, _key):
        return {'R': {'lon': 168.3, 'lat': -45.9, 'name': 'R'}, 'S': {'lon': 168.4, 'lat': -45.8, 'name': 'S'}}

    def fetch(self, _key, ref, start, end):
        t = self.t[ref][(self.t[ref] >= start) & (self.t[ref] <= end)]
        return t, np.zeros(t.size), np.full(t.size, 600.0)

    def check(self, _key, _refs):
        return {}


def test_an_event_gauges_fit_is_alarmed_on_the_daily_run_only(tmp_path, monkeypatch):
    # nine ES gauges deliver part of their 5-min heartbeats hours late, and most hourly runs raised them (0.18.0)
    config = make_config()
    del config.DATASETS['rain-1h']
    cfg = config.DATASETS['rain-10min']
    cfg['stations'] = {'R': {}, 'S': {}}
    hourly_run, daily_run = _at('11:34:00'), _at('12:34:00')
    beats = np.arange(daily_run - np.timedelta64(9, 'D'), daily_run, np.timedelta64(5, 'm')).astype('datetime64[us]')
    gauges, pub = _Gauges(R=beats, S=beats), runner.LocalPublisher(tmp_path)
    runner.create(config, gauges, pub, 'rain-10min', now=hourly_run - np.timedelta64(1, 'D'))
    alarms = []
    monkeypatch.setattr(runner, '_alarm', lambda name, ref, msg: alarms.append((name, ref, msg)))

    def alarmed(now):
        alarms.clear()
        assert runner.update(config, gauges, pub, now=now) == []
        return [(name, ref) for name, ref, msg in alarms if 'heartbeat' in msg]

    def hourly_window_misfits():
        start = _at('02:00:00')  # 11:00, less UPDATE_HOURS and LEAD_HOURS
        t, v, _q = gauges.fetch('rain', 'R', start, hourly_run)
        return runner.fit_alarm(config, cfg, 'R', t, v, start) is not None

    # late: since 05:00, two heartbeats of every half hour have not arrived yet
    gauges.t['R'] = beats[(beats < _at('05:00:00')) | (np.arange(beats.size) % 6 < 4)]
    assert hourly_window_misfits()  # the hourly window alone does look like a heartbeat that no longer fits
    assert alarmed(hourly_run) == []
    assert alarmed(daily_run) == []
    # changed: an hourly heartbeat for two days
    changed = _at('12:00:00') - np.timedelta64(2, 'D')
    gauges.t['R'] = beats[(beats < changed) | (np.arange(beats.size) % 12 == 0)]
    assert hourly_window_misfits()
    assert alarmed(hourly_run) == []
    assert alarmed(daily_run) == [('rain-10min', 'R')]


def test_a_tip_exactly_max_gap_after_the_last_reading_is_kept():
    # a silence of exactly max_gap is a live logger (coverage counts it alive), so the tip that ends it stays (review
    # wcrc-names-code-1, finding 5: '>=' here would drop 158 tips, 82.5 mm, at one ES gauge at 10 min)
    t = np.array([_at(s) for s in ('11:00:00', '11:05:00', '11:10:00', '11:20:00', '11:25:00', '11:30:00',
                                   '11:35:00', '11:40:00')])  # fmt: skip
    v = np.array([0, 0, 0, 0.5, 0, 0, 0, 0], 'float64')
    tt, vv = resample(t, v, statistic='sum', freq='10min', events=True, max_gap='10min')
    assert dict(zip((str(x)[11:16] for x in tt), vv.tolist(), strict=True))['11:10'] == 0.5


def test_the_outage_clause_removes_the_interval_the_reading_closes():
    # intervals are right-closed: a reading at 11:20:00 belongs to (11:10, 11:20], so that interval goes, and (11:20,
    # 11:30], alive from 11:20, stays (review wcrc-names-code-1, finding 5: the left-closed label would remove 11:20)
    t = np.array([_at(s) for s in ('10:00:00', '10:05:00', '10:10:00', '11:20:00', '11:25:00', '11:30:00',
                                   '11:35:00', '11:40:00')])  # fmt: skip
    v = np.array([0, 0, 0, 3.5, 0, 0, 0, 0], 'float64')
    tt, vv = resample(t, v, statistic='sum', freq='10min', events=True, max_gap='10min')
    out = dict(zip((str(x)[11:16] for x in tt), vv.tolist(), strict=True))
    assert '11:10' not in out and out['11:20'] == 0.0


# --- the configurations ------------------------------------------------------------------------------------------


def test_a_10_min_event_dataset_with_its_own_max_gap_is_accepted():
    runner.validate_config(make_config())


@pytest.mark.parametrize(
    ('datasets', 'series', 'match'),
    [
        ({'rain-10min': _ds('10min', 'rain-10min', {'R': {}})}, None, 'its own max_gap'),
        ({'rain-10min': _ds('10min', 'rain-10min', {'R': {}}, max_gap='15min')}, None, 'longer than its interval'),
        ({'rain-1h': _ds('1h', 'rain-1h', max_gap='2h')}, None, 'subhourly'),
        ({'rain-10min': _ds('10min', 'rain-10min', {'R': {}}, max_gap='10min')}, {'statistic': 'sum'}, 'slot'),
    ],
)
def test_a_dataset_max_gap_is_refused_where_it_does_not_belong(datasets, series, match):
    over = {'DATASETS': datasets}
    if series is not None:
        over |= {'SERIES': {'rain': series}, 'SLOTS': {'rain': {'R': 600}}}
    config = make_config(**over)
    with pytest.raises(ValueError, match=match):
        runner.validate_config(config)


def test_the_dataset_max_gap_reaches_the_sum():
    # the 10-min dataset sums with its own 10 min, not the series' 3 h: a 30-min silence is an outage there
    config = make_config()
    t = np.array([_at(s) for s in ('10:00:00', '10:05:00', '10:10:00', '10:40:00', '10:45:00', '10:50:00',
                                   '10:55:00', '11:00:00')])  # fmt: skip
    v = np.zeros(t.size)
    q = np.zeros(t.size)
    ten = _stored(config, 'rain-10min', t, v, q)
    labels = [str(np.datetime64(k, 'm'))[11:16] for k in ten]
    assert '10:10' not in labels and '10:20' not in labels and '10:30' not in labels
    assert '10:40' in labels


def test_datasets_adds_no_max_gap_unless_asked():
    kw ={'owner': 'x', 'abbrev': 'X', 'council': 'X Council', 'region': 'X', 'attribution': 'X'}
    plain = hilltop_council.datasets(**kw, interval='10min', subhourly=('precipitation',))
    assert all('max_gap' not in d for d in plain.values())
    asked = hilltop_council.datasets(**kw, interval='10min', subhourly=('precipitation', 'streamflow'),
                                     subhourly_max_gap='10min')  # fmt: skip
    assert asked['precipitation_10min']['max_gap'] == '10min'
    assert all('max_gap' not in d for n, d in asked.items() if n != 'precipitation_10min')
