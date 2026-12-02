"""runner 0.11.0: a source that serves only its last hours (the reach clamp), the last-reading rule, the operator
guard, the failure handling, and the as-given backfill (plan fenz-plan-1).

The decisive property: against a fake source that serves only the last 24 h (anchored to the hour, as the FENZ
API is), 6-hourly runs store exactly what one build over the whole record stores. It must hold at cron minutes
that make the first served reading complete an interval (:05-:19); at :25 it holds even without the clamp, so a
test only at :25 would prove nothing (both review arms).
"""

import types

import numpy as np
import pytest
from cfdb import open_dataset

from envlib_ingest_base import runner
from envlib_ingest_base.tests.test_runner import _meta

T0 = np.datetime64('2026-10-01T00:00', 'us')
T1 = np.datetime64('2026-10-12T00:00', 'us')
TEN = np.timedelta64(10, 'm')
HOUR = np.timedelta64(1, 'h')
STN = {'a_hv': (172.1, -43.1, 'Alpha'), 'b_hv': (172.2, -43.2, 'Bravo')}


def _ds(series, variable, stat, freq, key, *, stations=None, units='degC', enc=(1, -40, 60)):
    return {'series': series, 'metadata': _meta(variable, 'atmosphere', stat, freq) | {'processing_level': 'raw'},
            'variable': variable, 'units': units, 'standard_name': None,
            'encoding': dict(zip(('precision', 'min_value', 'max_value'), enc, strict=True)), 'member_key': key,
            'stations': stations, 'quality_code': False}  # fmt: skip


def make_config(**over):
    cfg = types.SimpleNamespace(
        SERIES={'temp': {}, 'rain': {}},
        DATASETS={
            'temp-1h': _ds('temp', 'temperature', 'mean', '1h', 'temp-1h'),
            'temp-10min': _ds('temp', 'temperature', 'point', '10min', 'temp-10min', stations={'a_hv': {}, 'b_hv': {}}),
            'rain-1h': _ds('rain', 'precipitation', 'sum', '1h', 'rain-1h', units='mm', enc=(1, 0, 500)),
            'rain-10min': _ds('rain', 'precipitation', 'sum', '10min', 'rain-10min', units='mm', enc=(1, 0, 500),
                              stations={'a_hv': {}, 'b_hv': {}}),
        },
        SLOTS={'temp': {}, 'rain': {'a_hv': 600, 'b_hv': 600}},
        UPDATE_HOURS=21, DEEP_DAYS=7, DEEP_UTC_HOUR=0, LEAD_HOURS=2, HORIZON_MARGIN_HOURS=24, LOCK_LEASE=None,
        SOURCE_REACH_HOURS=24, ACCEPTED_SUFFIXES=('hv',),
    )  # fmt: skip
    for k, v in over.items():
        setattr(cfg, k, v)
    return cfg


def _record(phase):
    t = np.arange(T0, T1 + np.timedelta64(1, 's'), TEN).astype('datetime64[us]')
    x = (t - T0) / HOUR
    temp = np.round(12 + 6 * np.sin(x / 3.8 + phase), 1)
    rain = np.where((np.arange(t.size) + int(phase * 10)) % 17 < 4, 0.2, 0.0)
    return t, {'temp': temp, 'rain': rain}


class ReachSource:
    """Serves each station's 10-min readings only for ``(L - 24 h, L]`` with ``L = floor_10min(now)``, and no
    reading newer than ``now - latency``: the FENZ API serves its last 144 slots ending at the newest slot (both
    review arms measured it live). ``record_values`` serves fixed hourly values for the as-given backfill."""

    def __init__(self, latency=None):
        self.rec = {'a_hv': _record(0.0), 'b_hv': _record(1.3)}
        self.now = T1
        self.latency = np.timedelta64(0, 'm') if latency is None else latency
        self.fetches = []
        self.refuse = set()  # (key, ref) refused with SeriesRefused
        self.dead = set()  # refs whose fetch raises
        self.denied = False
        self.extra = {}  # ref -> stations entry (e.g. an off-suffix ref)
        self.retired = {}
        self.values = {}  # (name, ref) -> (t, v)
        self.values_freq = '1h'
        self.broken = set()  # refs whose record() raises

    def stations(self, key):  # noqa: ARG002
        out = {r: {'lon': lon, 'lat': lat, 'name': n} for r, (lon, lat, n) in STN.items()}
        return out | self.extra

    def _served(self, ref, key):
        t, d = self.rec[ref]
        last = np.datetime64((int(self.now.astype('int64')) // 600_000_000) * 600_000_000, 'us')
        sel = (t > last - 24 * HOUR) & (t <= last) & (t <= self.now - self.latency)
        return t[sel], d[key][sel]

    def fetch(self, key, ref, start, end):
        self.fetches.append((key, ref))
        if self.denied:
            msg = 'HTTP 401'
            raise runner.SourceAccessDenied(msg)
        if ref in self.dead:
            msg = 'site down'
            raise ConnectionError(msg)
        if (key, ref) in self.refuse:
            msg = 'served in km/h'
            raise runner.SeriesRefused(msg)
        if ref not in self.rec:
            ref = 'a_hv'
        t, v = self._served(ref, key)
        sel = (t >= np.datetime64(start, 'us')) & (t <= np.datetime64(end, 'us'))
        return t[sel], v[sel], np.full(int(sel.sum()), np.nan)

    def check(self, key, refs):  # noqa: ARG002
        return {}

    def record(self, key, ref, start=None, end=None):
        if ref in self.broken:
            msg = 'HTTP 404 for a chunk'
            raise FileNotFoundError(msg)
        t, d = self.rec.get(ref, self.rec['a_hv'])
        sel = np.ones(t.size, bool)
        if start is not None:
            sel &= t >= np.datetime64(start, 'us')
        if end is not None:
            sel &= t <= np.datetime64(end, 'us')
        return t[sel], d[key][sel], np.full(int(sel.sum()), np.nan)

    def retired_stations(self, key):  # noqa: ARG002
        return dict(self.retired)

    def record_values(self, name, ref, start=None, end=None):  # noqa: ARG002
        t, v = self.values[(name, ref)]
        return t, v, self.values_freq


def _store(pub, cfg):
    with open_dataset(pub.path(cfg)) as ds:
        refs = [str(x) for x in ds['station_ref'].data]
        t = np.asarray(ds['time'].data).astype('datetime64[us]')
        v = np.asarray(ds[cfg['variable']].data, 'float64')
    return {(r, str(t[j])): float(v[i, j]) for i, r in enumerate(refs) for j in range(t.size) if not np.isnan(v[i, j])}


def _single(tmp_path, config, src, name, pub_start):
    """One build over the WHOLE record (not the 24-h window): the truth the runs must reproduce."""
    cfg = config.DATASETS[name]
    raw_start = pub_start - 2 * HOUR
    series = {}
    for ref in STN:
        t, v, q = src.record(cfg['series'], ref, raw_start, src.now - src.latency)
        vals = runner._trim(runner.dataset_values(config, cfg, ref, t, v, q, window_start=raw_start), pub_start)
        if vals is not None:
            series[ref] = vals
    pub = runner.LocalPublisher(tmp_path / 'single')
    (tmp_path / 'single').mkdir(exist_ok=True)
    pub.create(cfg, {r: src.stations(None)[r] for r in series}, series)
    return pub


def _replay(tmp_path, config, src, minute, n_runs=9):
    pub = runner.LocalPublisher(tmp_path / f'runs{minute}')
    (tmp_path / f'runs{minute}').mkdir(exist_ok=True)
    first = np.datetime64('2026-10-08T06:00', 'us') + np.timedelta64(minute, 'm')
    src.now = first
    for name in config.DATASETS:
        runner.create(config, src, pub, name, now=first)
    for k in range(1, n_runs):
        src.now = first + k * 6 * HOUR
        assert runner.update(config, src, pub, now=src.now) == []
    pub_start = runner._floor_hour(first) - runner._window_hours(config, config.DEEP_DAYS * 24) * HOUR
    return pub, pub_start


@pytest.mark.parametrize('minute', [5, 12, 19, 25])
def test_six_hourly_runs_against_a_24h_source_reproduce_a_single_build(tmp_path, minute):
    config, src = make_config(), ReachSource()
    pub, pub_start = _replay(tmp_path, config, src, minute)
    for name, cfg in config.DATASETS.items():
        assert _store(pub, cfg) == _store(_single(tmp_path, config, src, name, pub_start), cfg), name


def test_a_late_station_never_stores_its_still_filling_interval(tmp_path):
    # 35 min late: at 06:25 the newest reading is 05:50, so the hour 05:00-06:00 has 5 of its 6 readings, which
    # passes the coverage rule. It must not be stored until a run sees its 06:00 reading.
    config, src = make_config(), ReachSource(latency=np.timedelta64(35, 'm'))
    pub = runner.LocalPublisher(tmp_path)
    src.now = np.datetime64('2026-10-08T06:25', 'us')
    for name in config.DATASETS:
        runner.create(config, src, pub, name, now=src.now)
    temp, rain = _store(pub, config.DATASETS['temp-1h']), _store(pub, config.DATASETS['rain-1h'])
    assert ('a_hv', '2026-10-08T04:00:00.000000') in temp
    assert ('a_hv', '2026-10-08T05:00:00.000000') not in temp
    assert ('a_hv', '2026-10-08T04:00:00.000000') in rain
    assert ('a_hv', '2026-10-08T05:00:00.000000') not in rain
    # a 10-min point is the reading at its label: the newest one is stored
    assert ('a_hv', '2026-10-08T05:50:00.000000') in _store(pub, config.DATASETS['temp-10min'])


def test_an_interval_ending_exactly_at_the_last_reading_is_stored(tmp_path):
    # the normal FENZ case: the newest reading is 06:00, which completes the hour 05:00-06:00
    config, src = make_config(), ReachSource(latency=np.timedelta64(25, 'm'))
    pub = runner.LocalPublisher(tmp_path)
    src.now = np.datetime64('2026-10-08T06:25', 'us')
    for name in ('temp-1h', 'rain-1h', 'rain-10min'):
        runner.create(config, src, pub, name, now=src.now)
    assert ('a_hv', '2026-10-08T05:00:00.000000') in _store(pub, config.DATASETS['temp-1h'])
    assert ('a_hv', '2026-10-08T05:00:00.000000') in _store(pub, config.DATASETS['rain-1h'])
    assert ('a_hv', '2026-10-08T05:50:00.000000') in _store(pub, config.DATASETS['rain-10min'])


def test_late_station_runs_still_reproduce_a_single_build(tmp_path):
    config, src = make_config(), ReachSource(latency=np.timedelta64(35, 'm'))
    pub, pub_start = _replay(tmp_path, config, src, 25)
    for name, cfg in config.DATASETS.items():
        assert _store(pub, cfg) == _store(_single(tmp_path, config, src, name, pub_start), cfg), name


def test_the_window_is_clamped_to_the_reach():
    config = make_config()
    assert runner._window_hours(config, 7 * 24) == 21
    assert runner._window_hours(config, 6) == 6
    assert runner._window_hours(make_config(SOURCE_REACH_HOURS=None), 7 * 24) == 7 * 24
    del config.SOURCE_REACH_HOURS
    assert runner._window_hours(config, 7 * 24) == 7 * 24
    with pytest.raises(ValueError, match='leaves no window'):
        runner._window_hours(make_config(SOURCE_REACH_HOURS=3), 6)


def test_three_failed_runs_leave_a_hole_reported_as_unrecoverable(tmp_path, caplog):
    config, src = make_config(), ReachSource()
    pub = runner.LocalPublisher(tmp_path)
    first = np.datetime64('2026-10-08T06:12', 'us')
    src.now = first
    for name in config.DATASETS:
        runner.create(config, src, pub, name, now=first)
    src.now = first + 4 * 6 * HOUR  # runs at +6, +12 and +18 h failed
    failed = runner.update(config, src, pub, now=src.now)
    assert set(failed) == set(config.DATASETS)  # each reports the hole once, after merging its window
    assert 'unrecoverable from this source' in caplog.text and 'run a supervised backfill' not in caplog.text
    src.now += 6 * HOUR
    assert runner.update(config, src, pub, now=src.now) == []


# --- the operator guard ---------------------------------------------------------------------------------------


def _alarms(monkeypatch):
    got = []
    monkeypatch.setattr(runner, '_alarm', lambda name, ref, msg: got.append((name, ref, msg)))
    return got


def test_a_ref_without_an_accepted_suffix_is_dropped_with_an_alarm_and_the_rest_merge(tmp_path, monkeypatch):
    alarms = _alarms(monkeypatch)
    config, src = make_config(), ReachSource()
    pub = runner.LocalPublisher(tmp_path)
    src.now = np.datetime64('2026-10-08T06:12', 'us')
    src.extra = {'c_nw': {'lon': 172.3, 'lat': -43.3, 'name': 'NIWA site'}}
    for name in config.DATASETS:
        runner.create(config, src, pub, name, now=src.now)
    src.now += 6 * HOUR
    assert runner.update(config, src, pub, now=src.now) == []
    for cfg in config.DATASETS.values():
        refs = {k[0] for k in _store(pub, cfg)}
        assert refs == {'a_hv', 'b_hv'}
    assert ('operator-guard', 'c_nw') in {(a, b) for a, b, _ in alarms}
    newest = max(k[1] for k in _store(pub, config.DATASETS['temp-1h']))
    assert newest > '2026-10-08T10:00'  # the others advanced


def test_the_heal_and_both_backfills_drop_an_unaccepted_ref(tmp_path, monkeypatch):
    alarms = _alarms(monkeypatch)
    config, src = make_config(UPDATE_HOURS=6), ReachSource()
    pub = runner.LocalPublisher(tmp_path)
    src.now = np.datetime64('2026-10-08T06:12', 'us')
    runner.create(config, src, pub, 'temp-1h', now=src.now)
    src.extra = {'c_nw': {'lon': 172.3, 'lat': -43.3, 'name': 'NIWA site'}}
    src.now += 12 * HOUR  # a 6-h hole behind a 6-h window: the heal pass runs
    config.DATASETS = {'temp-1h': config.DATASETS['temp-1h']}
    assert runner.update(config, src, pub, now=src.now) == []
    assert 'c_nw' not in {k[0] for k in _store(pub, config.DATASETS['temp-1h'])}
    src.retired = {'old_st': {'lon': 171.5, 'lat': -44.5, 'name': 'Old ST'}}
    src.values = {('temp-1h', 'old_st'): _hourly('2026-09-01T00:00', 10)}
    runner.backfill(config, src, pub, 'temp-1h', ['old_st'], end=_first(pub, config, 'temp-1h'))
    runner.backfill_values(config, src, pub, 'temp-1h', ['old_st'], end=_first(pub, config, 'temp-1h'))
    assert 'old_st' not in {k[0] for k in _store(pub, config.DATASETS['temp-1h'])}
    assert sum(a == 'operator-guard' for a, _, _ in alarms) >= 3


def test_the_guard_settings_must_be_tuples():
    with pytest.raises(TypeError, match='tuple of non-empty strings'):
        runner._accepted(make_config(ACCEPTED_SUFFIXES='hv'), 'x', {'a_hv': None})
    with pytest.raises(TypeError, match='tuple of non-empty strings'):
        runner._accepted(make_config(ACCEPTED_REFS='poroporo'), 'x', {'a_hv': None})


def test_accepted_refs_are_the_reviewed_exceptions(tmp_path):
    config, src = make_config(ACCEPTED_REFS=('poroporo',)), ReachSource()
    src.extra = {'poroporo': {'lon': 178.3, 'lat': -37.8, 'name': 'Poroporo'}}
    src.now = np.datetime64('2026-10-08T06:12', 'us')
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, src, pub, 'temp-1h', now=src.now)
    assert 'poroporo' in {k[0] for k in _store(pub, config.DATASETS['temp-1h'])}


def test_no_accepted_suffixes_means_no_check(tmp_path):
    config, src = make_config(), ReachSource()
    del config.ACCEPTED_SUFFIXES
    src.extra = {'c_nw': {'lon': 172.3, 'lat': -43.3, 'name': 'NIWA site'}}
    src.now = np.datetime64('2026-10-08T06:12', 'us')
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, src, pub, 'temp-1h', now=src.now)
    assert 'c_nw' in {k[0] for k in _store(pub, config.DATASETS['temp-1h'])}


# --- failures -------------------------------------------------------------------------------------------------


def _first(pub, config, name):
    """The dataset's first stamp at create: every history backfill's ``end`` (0.11.1)."""
    return pub.first_stamp(config.DATASETS[name])


def _created(tmp_path, config, src):
    pub = runner.LocalPublisher(tmp_path)
    src.now = np.datetime64('2026-10-08T06:12', 'us')
    for name in config.DATASETS:
        runner.create(config, src, pub, name, now=src.now)
    src.now += 6 * HOUR
    return pub


def test_a_refused_series_is_skipped_and_alarmed_and_the_rest_runs(tmp_path, monkeypatch):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    alarms = _alarms(monkeypatch)
    src.refuse = {('temp', 'a_hv'), ('temp', 'b_hv')}  # the whole series, at every site
    assert runner.update(config, src, pub, now=src.now) == ['temp-1h', 'temp-10min']  # 0 stations returned data
    refused = [a for a in alarms if a[0].startswith('refused:')]
    assert refused == [('refused:temp', '*', "2 site(s) refused: served in km/h (e.g. ['a_hv', 'b_hv'])")]
    newest = max(k[1] for k in _store(pub, config.DATASETS['rain-1h']))
    assert newest > '2026-10-08T10:00'  # rain still advanced


def test_one_dead_site_serving_several_series_is_one_failure():
    src = ReachSource()
    src.dead = {'a_hv'}
    f = runner.Fetcher(src, stop_after=2)
    for key in ('temp', 'rain', 'temp', 'rain'):
        assert f.get(key, 'a_hv', T0, T1) is None
    assert f.failures == 1
    assert not f.stopped


def test_distinct_dead_sites_in_a_row_stop_the_run():
    src = ReachSource()
    src.dead = {'a_hv', 'b_hv', 'c_hv'}
    f = runner.Fetcher(src, stop_after=3)
    f.get('temp', 'a_hv', T0, T1)
    f.get('temp', 'b_hv', T0, T1)
    with pytest.raises(RuntimeError, match='3 sites failed in a row'):
        f.get('temp', 'c_hv', T0, T1)
    assert f.stopped


def test_config_sets_the_stop_threshold():
    config, src = make_config(STOP_AFTER_FAILURES=10), ReachSource()
    assert runner._fetcher(config, src).stop_after == 10
    assert runner._fetcher(make_config(), src).stop_after == runner.STOP_AFTER_FAILURES


def test_access_denied_stops_the_run_at_once(tmp_path):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    src.denied = True
    src.fetches.clear()
    failed = runner.update(config, src, pub, now=src.now)
    assert set(failed) == set(config.DATASETS)
    assert len(src.fetches) == 1  # no retry of every later site


def test_a_401_on_the_site_list_fails_every_dataset_with_the_access_alarm(tmp_path, monkeypatch):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    seen = []
    monkeypatch.setattr(runner, '_access_alarm', seen.append)

    def denied(_key):
        msg = 'HTTP 401 on the site list'
        raise runner.SourceAccessDenied(msg)

    src.stations = denied
    assert runner.update(config, src, pub, now=src.now) == list(config.DATASETS)
    assert len(seen) == 1


def test_the_failure_streak_is_per_dataset_and_failed_lists_only_failures(tmp_path):
    config, src = make_config(STOP_AFTER_FAILURES=2), ReachSource()
    pub = _created(tmp_path, config, src)
    src.dead = {'b_hv'}  # one dead site: never two in a row within a dataset
    assert runner.update(config, src, pub, now=src.now) == []
    src.now += 6 * HOUR
    src.dead = {'a_hv', 'b_hv'}  # both dead: the first dataset stops the run
    failed = runner.update(config, src, pub, now=src.now)
    assert failed == list(config.DATASETS)  # temp-1h failed, so all later ones are listed
    # a stop in a later dataset does not list the earlier, successful ones
    src.now += 6 * HOUR
    src.dead = set()
    orig = src.fetch

    def fetch(key, ref, start, end):
        if key == 'rain':
            msg = 'down'
            raise ConnectionError(msg)
        return orig(key, ref, start, end)

    src.fetch = fetch
    failed = runner.update(config, src, pub, now=src.now)
    assert failed == ['rain-1h', 'rain-10min']


def test_a_renamed_ref_at_a_stored_location_is_dropped_with_an_alarm(tmp_path, monkeypatch):
    alarms = _alarms(monkeypatch)
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    lon, lat, _ = STN['a_hv']
    src.extra = {'alpha_hv': {'lon': lon, 'lat': lat, 'name': 'Alpha renamed'}}
    src.rec['alpha_hv'] = src.rec['a_hv']
    stations = src.stations
    src.stations = lambda key: {k: v for k, v in stations(key).items() if k != 'a_hv'}
    assert runner.update(config, src, pub, now=src.now) == []
    assert ('station-ref-clash', 'alpha_hv') in {(a, b) for a, b, _ in alarms}
    newest_b = max(k[1] for k in _store(pub, config.DATASETS['temp-1h']) if k[0] == 'b_hv')
    assert newest_b > '2026-10-08T10:00'  # b_hv kept merging


# --- the as-given backfill --------------------------------------------------------------------------------------


def _hourly(start, n, phase=0.0):
    t = np.arange(n) * np.timedelta64(1, 'h') + np.datetime64(start, 'us')
    return t.astype('datetime64[us]'), np.round(10 + np.sin(np.arange(n) / 5 + phase), 1)


def test_as_given_values_prepend_history_and_never_replace_stored_values(tmp_path):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    cfg = config.DATASETS['temp-1h']
    before = _store(pub, cfg)
    first_live = min(k[1] for k in before)
    t, v = _hourly('2026-09-20T00:00', 24 * 20)  # overlaps the live data at its end
    src.values = {('temp-1h', 'a_hv'): (t, v + 30)}  # +30 marks them (live values stay below 19)
    res = runner.backfill_values(config, src, pub, 'temp-1h', ['a_hv'], end=src.now)  # an explicit repair end
    after = _store(pub, cfg)
    assert {k: after[k] for k in before} == before  # nothing stored is replaced
    new = {k: x for k, x in after.items() if k not in before}
    assert new and all(x > 35 for x in new.values())
    assert min(k[1] for k in new) == '2026-09-20T00:00:00.000000'
    assert all(k[0] == 'a_hv' for k in new)
    assert any(k[1] >= first_live for k in new)  # the explicit end let it fill live-era holes
    assert res['report']['prepended_steps'] > 0


def test_as_given_off_grid_stamps_are_refused(tmp_path):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    t, v = _hourly('2026-09-20T00:30', 5)
    src.values = {('temp-1h', 'a_hv'): (t, v), ('temp-1h', 'b_hv'): _hourly('2026-09-20T00:00', 5)}
    res = runner.backfill_values(config, src, pub, 'temp-1h', ['a_hv', 'b_hv'], end=_first(pub, config, 'temp-1h'))
    assert 'off the 1h grid' in res['skipped']['a_hv'] and res['merged'] == 1


def test_as_given_keeps_only_start_to_end(tmp_path):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    t, v = _hourly('2026-09-20T00:00', 48)
    src.values = {('temp-1h', 'a_hv'): (t, v)}
    runner.backfill_values(config, src, pub, 'temp-1h', ['a_hv'], start='2026-09-20T05:30', end='2026-09-21T02:30')
    keys = sorted(k[1] for k in _store(pub, config.DATASETS['temp-1h']) if k[1] < '2026-10-01')
    assert keys[0] == '2026-09-20T05:00:00.000000'
    assert keys[-1] == '2026-09-21T01:00:00.000000'


def test_as_given_refuses_a_dataset_with_quality_codes(tmp_path):
    config, src = make_config(), ReachSource()
    config.DATASETS['temp-1h']['quality_code'] = True
    with pytest.raises(RuntimeError, match='quality codes'):
        runner.backfill_values(config, src, runner.LocalPublisher(tmp_path), 'temp-1h', ['a_hv'])


def test_both_backfills_take_retired_stations(tmp_path):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    src.retired = {'old_hv': {'lon': 171.0, 'lat': -44.0, 'name': 'Old'}, 'gone_hv': {'lon': 171.2, 'lat': -44.2,
                                                                                        'name': 'Gone'}}  # fmt: skip
    src.values = {('temp-1h', 'old_hv'): _hourly('2026-09-01T00:00', 10)}
    runner.backfill_values(config, src, pub, 'temp-1h', ['old_hv'], end=_first(pub, config, 'temp-1h'))
    runner.backfill(config, src, pub, 'temp-1h', ['gone_hv'], start='2026-10-02', end='2026-10-03')
    refs = {k[0] for k in _store(pub, config.DATASETS['temp-1h'])}
    assert {'old_hv', 'gone_hv'} <= refs


def test_a_ref_both_retired_and_live_is_refused(tmp_path):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    src.retired = {'a_hv': {'lon': 171.0, 'lat': -44.0, 'name': 'Old site'}}
    with pytest.raises(RuntimeError, match='both retired and live'):
        runner.backfill(config, src, pub, 'temp-1h', ['a_hv'], end=_first(pub, config, 'temp-1h'))


def test_backfills_need_an_end_and_the_create_stamp_keeps_them_history_only(tmp_path):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    cfg = config.DATASETS['temp-1h']
    before = _store(pub, cfg)
    first = min(k[1] for k in before)
    src.values = {('temp-1h', 'a_hv'): _hourly('2026-09-20T00:00', 24 * 25)}
    for fn in (runner.backfill_values, runner.backfill):  # the old default end moved back with the first backfill
        with pytest.raises(ValueError, match='needs an explicit end'):
            fn(config, src, pub, 'temp-1h', ['a_hv'])
    end = _first(pub, config, 'temp-1h')
    runner.backfill_values(config, src, pub, 'temp-1h', ['a_hv'], end=end)
    runner.backfill(config, src, pub, 'temp-1h', ['b_hv'], start='2026-10-01', end=end)
    after = _store(pub, cfg)
    # the second backfill stores history although the first one moved the dataset's first stamp back to 09-20
    assert any(k[0] == 'b_hv' and k[1] < first for k in after)
    assert {k: v for k, v in after.items() if k[1] >= first} == before  # the live period is untouched
    assert any(k[1] < first for k in after)


def test_as_given_refuses_values_at_another_interval_and_honours_the_station_table(tmp_path):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    src.values = {('temp-10min', 'a_hv'): _hourly('2026-09-20T00:00', 5)}
    with pytest.raises(RuntimeError, match="supplies '1h' values, the dataset is '10min'"):
        runner.backfill_values(config, src, pub, 'temp-10min', ['a_hv'], end=_first(pub, config, 'temp-10min'))
    config.DATASETS['temp-10min']['stations'] = {'b_hv': {}}
    src.values_freq = '10min'
    res = runner.backfill_values(config, src, pub, 'temp-10min', ['a_hv'], end=_first(pub, config, 'temp-10min'))
    assert res['skipped'] == {'a_hv': 'not in the dataset station table'}


def test_as_given_duplicates_and_failed_records_are_skipped_and_named(tmp_path):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    t, v = _hourly('2026-09-20T00:00', 3)
    src.values = {('temp-1h', 'a_hv'): (np.concatenate([t, t[:1]]), np.concatenate([v, [22.0]]))}
    res = runner.backfill_values(config, src, pub, 'temp-1h', ['a_hv', 'b_hv'], end=_first(pub, config, 'temp-1h'))
    assert res['skipped']['a_hv'] == '1 duplicate stamp(s)'
    assert res['skipped']['b_hv'].startswith('record failed: KeyError')
    src.broken = {'b_hv'}
    res = runner.backfill(
        config, src, pub, 'temp-1h', ['a_hv', 'b_hv'], start='2026-10-02', end=_first(pub, config, 'temp-1h')
    )
    assert res['merged'] == 1 and res['skipped']['b_hv'].startswith('record failed: FileNotFoundError')


# --- the station_ref guard (tsortho) ------------------------------------------------------------------------


def test_a_different_ref_at_a_stored_location_is_refused(tmp_path):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    cfg = config.DATASETS['temp-1h']
    before = _store(pub, cfg)
    t, v = _hourly('2026-09-20T00:00', 5)
    alias = {'a_b_hv': {'lon': STN['a_hv'][0], 'lat': STN['a_hv'][1], 'name': 'Alpha B'}}
    with pytest.raises(ValueError, match='different station_ref'):
        pub.update(cfg, alias, {'a_b_hv': (t, v)})
    assert _store(pub, cfg) == before
    t2, v2 = _hourly('2026-10-08T00:00', 3)
    pub.update(cfg, {'a_hv': src.stations(None)['a_hv']}, {'a_hv': (t2, v2)})  # the stored ref still merges


# --- the rest -----------------------------------------------------------------------------------------------


def test_the_publisher_needs_no_public_url_for_a_private_bucket():
    creds = {'access_key_id': 'k', 'access_key': 's', 'bucket': 'private', 'endpoint_url': 'https://s3.example',
             'db_key': 'restricted'}  # fmt: skip
    pub = runner.CommonsPublisher({}, creds, '/tmp')  # noqa: S108 - never written
    with pytest.raises(ValueError, match='private = true'):
        pub._member({'member_key': 'niwa-temperature'})
    pub = runner.CommonsPublisher({}, creds | {'private': True}, '/tmp')  # noqa: S108
    conn = pub._member({'member_key': 'niwa-temperature'})
    assert conn.db_url is None
    pub = runner.CommonsPublisher({}, creds | {'db_url': 'https://b2.example/file/x'}, '/tmp')  # noqa: S108
    assert pub._member({'member_key': 'k'}).db_url == 'https://b2.example/file/x/k'


def test_an_old_envlib_is_refused(monkeypatch):
    monkeypatch.setattr(runner.envlib, '__version__', '0.1.9')
    with pytest.raises(RuntimeError, match=r'older than 0\.2\.0'):
        runner._assert_envlib()
    for ok in ('0.2.0', '0.2', '0.2.0rc1', '0.10.1'):
        monkeypatch.setattr(runner.envlib, '__version__', ok)
        runner._assert_envlib()


def test_check_runs_the_adapter_check():
    config, src = make_config(), ReachSource()
    calls = []
    src.check = lambda key, _refs: calls.append(key) or {}
    out = runner.check(config, src, now=np.datetime64('2026-10-08T06:00', 'us'))
    assert sorted(calls) == ['rain', 'temp'] and out['refused_by_check'] == {'rain': {}, 'temp': {}}


def test_a_failure_streak_does_not_carry_into_the_next_dataset(tmp_path):
    # Fable's case: the last site of one series and the first of the next are dead. Counted across datasets that
    # is two in a row and stops the run; counted per dataset, each dataset sees one failure and merges the rest.
    config, src = make_config(STOP_AFTER_FAILURES=2), ReachSource()
    pub = _created(tmp_path, config, src)
    src.extra = {'z_hv': {'lon': 172.9, 'lat': -43.9, 'name': 'Zulu'}}
    src.dead = {'a_hv', 'z_hv'}
    assert runner.update(config, src, pub, now=src.now) == []


def test_end_must_be_an_iso_date_or_date_time(tmp_path):
    config, src = make_config(), ReachSource()
    pub = _created(tmp_path, config, src)
    src.values = {('temp-1h', 'a_hv'): _hourly('2026-09-20T00:00', 5)}
    for bad in ('20261130', '2025-01', '2026-10-01 00:00', '2026-10-01T00:00+13:00'):
        with pytest.raises(ValueError, match='not an ISO date'):
            runner.backfill_values(config, src, pub, 'temp-1h', ['a_hv'], end=bad)
    for good in ('2026-10-01', '2026-10-01T00:00Z', '2026-10-01T00:00:00'):
        assert runner.backfill_values(config, src, pub, 'temp-1h', ['a_hv'], end=good)['merged'] == 1


def test_create_logs_the_first_stamp_for_end(tmp_path, caplog):
    config, src = make_config(), ReachSource()
    caplog.set_level('INFO')
    pub = _created(tmp_path, config, src)
    first = str(_first(pub, config, 'temp-1h'))[:19]
    assert f'temp-1h: first stamp {first}: pass it as --end' in caplog.text


def test_two_batches_store_what_one_batch_stores(tmp_path):
    config, src = make_config(), ReachSource()
    src.values = {('temp-1h', r): _hourly('2026-09-20T00:00', 24 * 5) for r in ('a_hv', 'b_hv')}
    (tmp_path / 'one').mkdir()
    (tmp_path / 'two').mkdir()
    one = _created(tmp_path / 'one', config, src)
    end = _first(one, config, 'temp-1h')
    runner.backfill_values(config, src, one, 'temp-1h', ['a_hv', 'b_hv'], end=end)
    two = _created(tmp_path / 'two', config, src)
    for batch in (['a_hv'], ['b_hv']):
        runner.backfill_values(config, src, two, 'temp-1h', [batch[0]], end=end)
    cfg = config.DATASETS['temp-1h']
    assert _store(one, cfg) == _store(two, cfg)
    assert sum(k[1] < str(end) for k in _store(two, cfg)) > 0
