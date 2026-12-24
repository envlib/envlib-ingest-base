"""runner: the cron loop, create and backfill, against a fake adapter and local cfdb files.

The decisive property is that a sequence of hourly updates (each a short raw window with a head start,
merged with the real merge_dataset) stores exactly what one build over the whole period stores, for
regular logging. The others: one fetch per series per run, each guard, the alarm, quality codes, healing a
hole, and the supervised backfill.
"""

import types

import numpy as np
import pytest
from cfdb import open_dataset

from envlib_ingest_base import runner
from envlib_ingest_base.tsortho import build_local

T_END = np.datetime64('2026-11-20T12:00', 'us')  # the fake's data runs to here
T_BEGIN = np.datetime64('2026-10-01T00:00', 'us')
STN = {
    'A': (177.9, -38.5, 'Alpha'),
    'B': (177.8, -38.4, 'Bravo'),
    'C': (177.6, -38.2, 'Charlie'),
    'R': (177.7, -38.3, 'Rain gauge'),
}


def _meta(variable, feature, stat, freq):
    return {'feature': feature, 'variable': variable, 'method': 'sensor_recording', 'product_code': None,
            'processing_level': 'preliminary', 'owner': 'test', 'aggregation_statistic': stat,
            'frequency_interval': freq, 'utc_offset': '+00:00', 'spatial_resolution': 'point', 'version': '1',
            'license': 'CC-BY-4.0', 'attribution': 'Test'}  # fmt: skip


def _ds(series, variable, stat, freq, key, *, stations=None, units='m^3/s', enc=(3, 0, 20000)):
    feature = 'atmosphere' if variable == 'precipitation' else 'waterway'
    return {'series': series, 'metadata': _meta(variable, feature, stat, freq), 'variable': variable,
            'units': units, 'standard_name': None, 'encoding': dict(zip(('precision', 'min_value', 'max_value'), enc,
            strict=True)), 'member_key': key, 'stations': stations, 'quality_code': True}  # fmt: skip


def make_config(**over):
    cfg = types.SimpleNamespace(
        SERIES={'flow': {}, 'rain': {}},
        DATASETS={
            'flow-1h': _ds('flow', 'streamflow', 'mean', '1h', 'flow-1h'),
            'flow-10min': _ds('flow', 'streamflow', 'mean', '10min', 'flow-10min',
                              stations={'A': {}, 'B': {}, 'C': {}}),
            'rain-1h': _ds('rain', 'precipitation', 'sum', '1h', 'rain-1h', units='mm', enc=(1, 0, 1000)),
            'rain-10min': _ds('rain', 'precipitation', 'sum', '10min', 'rain-10min', units='mm', enc=(1, 0, 1000),
                              stations={'R': {}}),
        },
        SLOTS={'flow': {'A': 300, 'B': 60, 'C': 420}, 'rain': {'R': 60}},
        UPDATE_HOURS=6, DEEP_DAYS=7, DEEP_UTC_HOUR=12, LEAD_HOURS=2, HORIZON_MARGIN_HOURS=24, LOCK_LEASE=None,
    )  # fmt: skip
    for k, v in over.items():
        setattr(cfg, k, v)
    return cfg


def _flow(step_s, phase):
    t = np.arange(T_BEGIN, T_END + np.timedelta64(1, 's'), np.timedelta64(step_s, 's')).astype('datetime64[us]')
    x = (t - T_BEGIN) / np.timedelta64(1, 'h')
    v = np.round(20 + 5 * np.sin(x / 7 + phase), 3)
    q = np.where((x // 37) % 5 == 0, 400.0, 600.0)
    return t, v, q


def _rain():
    t = np.arange(T_BEGIN, T_END + np.timedelta64(1, 's'), np.timedelta64(60, 's')).astype('datetime64[us]')
    i = np.arange(t.size)
    v = np.where((i % 97 < 6) | (i % 61 == 0), 0.2, 0.0)
    q = np.where((i // 1000) % 7 == 0, 0.0, 600.0)
    return t, v, q


class FakeAdapter:
    """Serves synthetic raw readings, available up to ``self.now`` (a station's data arrive as it logs)."""

    def __init__(self):
        # C logs every 7 min, so a window's start falls between its readings (the head start matters there)
        self.data = {
            ('flow', 'A'): _flow(300, 0.0),
            ('flow', 'B'): _flow(60, 1.0),
            ('flow', 'C'): _flow(420, 2.0),
            ('rain', 'R'): _rain(),
        }
        self.now = T_END
        self.fetches = []
        self.refused = {}
        self.checks = 0

    def stations(self, key):
        refs = sorted(r for k, r in self.data if k == key)
        return {r: {'lon': STN[r][0], 'lat': STN[r][1], 'name': STN[r][2]} for r in refs}

    def fetch(self, key, ref, start, end):
        self.fetches.append((key, ref, start, end))
        t, v, q = self.data[(key, ref)]
        sel = (t >= np.datetime64(start, 'us')) & (t <= np.datetime64(end, 'us')) & (t <= self.now)
        return t[sel], v[sel], q[sel]

    def check(self, key, refs):
        self.checks += 1
        return {r: why for (k, r), why in self.refused.items() if k == key and r in refs}

    def record(self, key, ref, start=None, end=None):
        t, v, q = self.data[(key, ref)]
        sel = t <= self.now
        if start is not None:
            sel &= t >= np.datetime64(start, 'us')
        if end is not None:
            sel &= t <= np.datetime64(end, 'us')
        return t[sel], v[sel], q[sel]


def _read(pub, cfg):
    with open_dataset(pub.path(cfg)) as ds:
        refs = [str(x) for x in ds['station_ref'].data]
        t = np.asarray(ds['time'].data).astype('datetime64[us]')
        return t, refs, np.asarray(ds[cfg['variable']].data, 'float64'), np.asarray(ds['quality_code'].data, 'float64')


def _single_build(tmp_path, config, adapter, name, start_pub, raw_start):
    """One build over the whole period: the reference every update sequence must reproduce."""
    cfg = config.DATASETS[name]
    stations = adapter.stations(cfg['series'])
    series = {}
    for ref in runner._refs(cfg, stations):
        t, v, q = adapter.fetch(cfg['series'], ref, raw_start, adapter.now)
        vals = runner._trim(runner.dataset_values(config, cfg, ref, t, v, q, window_start=raw_start), start_pub)
        if vals is not None:
            series[ref] = vals
    ref_pub = runner.LocalPublisher(tmp_path / 'single')
    (tmp_path / 'single').mkdir(exist_ok=True)
    ref_pub.create(cfg, {r: stations[r] for r in series}, series)
    return ref_pub


HOUR = np.timedelta64(1, 'h')


def _runs(adapter, config, pub, first, n, *, step=HOUR, allow_failures=False):
    for k in range(n):
        adapter.now = first + k * step
        failed = runner.update(config, adapter, pub, now=adapter.now)
        assert allow_failures or failed == []


# --- the decisive property ----------------------------------------------------------------------------------


def test_hourly_updates_reproduce_a_single_build(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    created = np.datetime64('2026-11-17T03:17', 'us')
    adapter.now = created
    for name in config.DATASETS:
        runner.create(config, adapter, pub, name, now=created)
    _runs(adapter, config, pub, created + np.timedelta64(43, 'm'), 34)  # crosses 12 UTC: one deep sweep
    start_pub = runner._floor_hour(created) - np.timedelta64(7 * 24, 'h')
    for name, cfg in config.DATASETS.items():
        ref_pub = _single_build(tmp_path, config, adapter, name, start_pub, start_pub - np.timedelta64(2, 'h'))
        t1, r1, v1, q1 = _read(pub, cfg)
        t2, r2, v2, q2 = _read(ref_pub, cfg)
        assert r1 == r2, name
        assert np.array_equal(t1, t2), name
        assert np.array_equal(v1, v2, equal_nan=True), (
            name,
            np.argwhere(~((v1 == v2) | (np.isnan(v1) & np.isnan(v2))))[:5],
        )
        assert np.array_equal(q1, q2, equal_nan=True), name


def test_without_the_head_start_updates_store_partial_first_intervals(tmp_path):
    # the control: with no lead, a window's first 10-min mean is computed from a partial interval
    config, adapter = make_config(LEAD_HOURS=0), FakeAdapter()
    config.DATASETS = {'flow-1h': config.DATASETS['flow-1h']}
    adapter.data[('flow', 'A')] = _flow(420, 0.0)  # 7-min logging: windows open between readings
    pub = runner.LocalPublisher(tmp_path)
    created = np.datetime64('2026-11-17T03:17', 'us')
    adapter.now = created
    runner.create(config, adapter, pub, 'flow-1h', now=created)
    _runs(adapter, config, pub, created + np.timedelta64(43, 'm'), 12)
    start_pub = runner._floor_hour(created) - np.timedelta64(7 * 24, 'h')
    ref_pub = _single_build(tmp_path, make_config(), adapter, 'flow-1h', start_pub, start_pub - np.timedelta64(2, 'h'))
    cfg = config.DATASETS['flow-1h']
    v1, v2 = _read(pub, cfg)[2], _read(ref_pub, cfg)[2]
    n = min(v1.shape[1], v2.shape[1])
    assert not np.array_equal(v1[:, :n], v2[:, :n], equal_nan=True)


# --- one fetch per series per run -----------------------------------------------------------------------------


def test_each_series_is_fetched_once_per_run(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    for name in config.DATASETS:
        runner.create(config, adapter, pub, name, now=T_END)
    adapter.fetches.clear()
    runner.update(config, adapter, pub, now=T_END + np.timedelta64(1, 'h'))
    assert sorted((k, r) for k, r, *_ in adapter.fetches) == [
        ('flow', 'A'),
        ('flow', 'B'),
        ('flow', 'C'),
        ('rain', 'R'),
    ]


# --- guards ---------------------------------------------------------------------------------------------------


def test_a_missing_remote_fails_that_dataset_only(tmp_path, caplog):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, adapter, pub, 'flow-1h', now=T_END)
    failed = runner.update(config, adapter, pub, now=T_END)
    assert sorted(failed) == ['flow-10min', 'rain-10min', 'rain-1h']
    assert 'run `create --dataset rain-1h` (the cron never creates)' in caplog.text
    assert not (tmp_path / 'rain-1h.cfdb').exists()  # nothing was created


def test_create_refuses_an_existing_remote_and_backfill_a_missing_one(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    with pytest.raises(RuntimeError, match='does not exist'):
        runner.backfill(config, adapter, pub, 'flow-1h', ['A'])
    runner.create(config, adapter, pub, 'flow-1h', now=T_END)
    with pytest.raises(RuntimeError, match='already exists'):
        runner.create(config, adapter, pub, 'flow-1h', now=T_END)


def test_zero_data_fails_the_dataset(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    for name in config.DATASETS:
        runner.create(config, adapter, pub, name, now=T_END)
    failed = runner.update(config, adapter, pub, now=T_END + np.timedelta64(30, 'D'))  # the fake has no data then
    assert sorted(failed) == sorted(config.DATASETS)


def test_the_horizon_guard_refuses_data_older_than_the_window():
    s = {'A': (np.array([T_END - np.timedelta64(40, 'h')]), np.array([1.0]))}
    runner._assert_within_horizon('x', s, T_END, 8, 36)  # inside 44 h
    with pytest.raises(RuntimeError, match='ABORT'):
        runner._assert_within_horizon('x', s, T_END, 8, 24)


def test_a_run_of_fetch_failures_stops_the_run(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    for name in config.DATASETS:
        runner.create(config, adapter, pub, name, now=T_END)

    def boom(*_a):
        msg = 'server down'
        raise ConnectionError(msg)

    adapter.fetch = boom
    failed = runner.update(config, adapter, pub, now=T_END)
    assert sorted(failed) == sorted(config.DATASETS)


def test_a_hole_behind_the_window_is_healed_and_a_deep_one_raises(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    created = np.datetime64('2026-11-01T03:00', 'us')
    adapter.now = created
    runner.create(config, adapter, pub, 'flow-1h', now=created)
    config.DATASETS = {'flow-1h': config.DATASETS['flow-1h']}
    later = created + np.timedelta64(3, 'D') + np.timedelta64(20, 'm')  # the cron was down for three days
    adapter.now = later
    assert runner.update(config, adapter, pub, now=later) == []
    t, _r, v, _q = _read(pub, config.DATASETS['flow-1h'])
    assert not np.isnan(v[:, (t > created) & (t < later - np.timedelta64(2, 'h'))]).any()  # healed
    far = later + np.timedelta64(9, 'D')
    adapter.now = far
    with pytest.raises(RuntimeError, match='supervised backfill'):
        runner._update_dataset(config, 'flow-1h', config.DATASETS['flow-1h'], adapter.stations('flow'),
                               runner.Fetcher(adapter), pub, far, 6, far - np.timedelta64(8, 'h'),
                               far - np.timedelta64(6, 'h'), deep=False)  # fmt: skip


# --- the alarm, the measurement check and quality codes --------------------------------------------------------


def test_the_alarm_fires_when_a_station_logs_coarser_than_its_slot(tmp_path, monkeypatch):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    for name in config.DATASETS:
        runner.create(config, adapter, pub, name, now=T_END - np.timedelta64(1, 'D'))
    alarms = []
    monkeypatch.setattr(runner, '_alarm', lambda name, ref, _msg: alarms.append((name, ref)))
    runner.update(config, adapter, pub, now=T_END)
    assert alarms == []  # clean logging
    t, v, q = adapter.data[('flow', 'A')]
    adapter.data[('flow', 'A')] = (t[::3], v[::3], q[::3])  # now every 15 min, slot 5 min
    t, v, q = adapter.data[('rain', 'R')]
    adapter.data[('rain', 'R')] = (t[::15], v[::15] * 15, q[::15])  # 15-min totals, slot 1 min
    runner.update(config, adapter, pub, now=T_END)  # the daily run (12 UTC)
    assert sorted(alarms) == [('flow-10min', 'A'), ('rain-10min', 'R')]
    alarms.clear()
    runner.update(config, adapter, pub, now=T_END - np.timedelta64(1, 'h'))  # and an hourly one: neither logs events
    assert sorted(alarms) == [('flow-10min', 'A'), ('rain-10min', 'R')]


def test_the_daily_check_drops_a_refused_station(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    for name in config.DATASETS:
        runner.create(config, adapter, pub, name, now=T_END - np.timedelta64(2, 'D'))
    adapter.refused = {('flow', 'B'): 'units changed'}
    adapter.fetches.clear()
    runner.update(config, adapter, pub, now=np.datetime64('2026-11-20T12:20', 'us'))  # the deep hour
    assert adapter.checks == 2 and ('flow', 'B') not in [(k, r) for k, r, *_ in adapter.fetches]
    adapter.fetches.clear()
    runner.update(config, adapter, pub, now=np.datetime64('2026-11-20T11:20', 'us'))  # not the deep hour
    assert adapter.checks == 2 and ('flow', 'B') in [(k, r) for k, r, *_ in adapter.fetches]


def test_quality_codes_are_the_worst_of_each_interval(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, adapter, pub, 'rain-10min', now=T_END)
    t, _r, v, q = _read(pub, config.DATASETS['rain-10min'])
    rt, _rv, rq = adapter.data[('rain', 'R')]
    # every stored interval, against its own readings in (L, L + 10 min] (0 ranks below 600)
    for k in np.flatnonzero(~np.isnan(v[0])):
        sel = (rt > t[k]) & (rt <= t[k] + np.timedelta64(10, 'm'))
        assert q[0, k] == (0.0 if (rq[sel] == 0).any() else rq[sel].min()), t[k]
    assert set(np.unique(q[~np.isnan(q)]).tolist()) == {0.0, 600.0}


# --- backfill -------------------------------------------------------------------------------------------------


def test_backfill_adds_history_and_fills_only_what_is_missing(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    created = np.datetime64('2026-11-20T03:00', 'us')
    adapter.now = created
    runner.create(config, adapter, pub, 'flow-1h', now=created)
    # an explicit end reaches into the live period (a repair): the overlap is what this test checks
    res = runner.backfill(config, adapter, pub, 'flow-1h', ['A', 'B', 'C'], end=adapter.now)
    assert res['merged'] == 3 and res['report']['prepended_steps'] > 0
    assert res['report']['kept_existing'] > 0 and res['report']['kept_existing_differs'] == 0
    # equals one build over the whole record
    cfg = config.DATASETS['flow-1h']
    stations = adapter.stations('flow')
    series = {r: runner.dataset_values(config, cfg, r, *adapter.record('flow', r)) for r in ('A', 'B', 'C')}
    (tmp_path / 'ref').mkdir()
    build_local(tmp_path / 'ref' / 'x.cfdb', runner.Metadata(**cfg['metadata']), stations, series,
                **runner._build_kwargs(cfg))  # fmt: skip
    with open_dataset(str(tmp_path / 'ref' / 'x.cfdb')) as ds:
        ref_t, ref_v = np.asarray(ds['time'].data), np.asarray(ds['streamflow'].data, 'float64')
    t, _r, v, _q = _read(pub, cfg)
    assert np.array_equal(t.astype(ref_t.dtype), ref_t)
    assert np.array_equal(v, ref_v, equal_nan=True)


def test_backfill_skips_a_subhourly_station_without_a_confirmed_start_and_an_unknown_one(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, adapter, pub, 'flow-10min', now=T_END)
    config.DATASETS['flow-10min']['stations']['A'] = {'start': '2026-11-01'}
    res = runner.backfill(config, adapter, pub, 'flow-10min', ['A', 'B', 'C', 'Z'], end=adapter.now)
    assert res['merged'] == 1
    assert res['skipped'] == {'B': 'no confirmed start in the station table',
                              'C': 'no confirmed start in the station table',
                              'Z': 'not a live or retired site'}  # fmt: skip
    t, refs, v, _q = _read(pub, config.DATASETS['flow-10min'])
    a = refs.index('A')
    assert t[0] == np.datetime64('2026-11-01T00:00') and not np.isnan(v[a, 0])


def test_check_reports_the_station_tables_against_the_site_list():
    config, adapter = make_config(), FakeAdapter()
    config.DATASETS['flow-10min']['stations'] = {'A': {}, 'Q': {}}
    out = runner.check(config, adapter, now=T_END)['datasets']['flow-10min']
    assert out == {'stations': 1, 'table_refs_not_in_site_list': ['Q'], 'usable_sites_not_in_table': ['B', 'C']}


def test_the_sum_alarm_fires_on_a_straddle_alone_and_on_a_low_stored_share_alone(monkeypatch):
    config = make_config()
    cfg = config.DATASETS['rain-10min']
    t = T_END - np.arange(10)[::-1] * np.timedelta64(1, 'm')
    report = {'straddled': 1, 'stored_frac': 1.0}
    monkeypatch.setattr(runner, 'fit_report', lambda *_a, **_k: report)
    assert 'straddled' in runner.fit_alarm(config, cfg, 'R', t, np.zeros(10), t[0])
    report.update(straddled=0, stored_frac=0.5)
    assert 'stored share' in runner.fit_alarm(config, cfg, 'R', t, np.zeros(10), t[0])
    report.update(straddled=0, stored_frac=0.95)
    assert runner.fit_alarm(config, cfg, 'R', t, np.zeros(10), t[0]) is None


def test_create_all_fetches_each_series_once_and_skips_existing_datasets(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, adapter, pub, 'rain-1h', now=T_END)
    adapter.fetches.clear()
    made = runner.create_all(config, adapter, pub, now=T_END)
    assert made == ['flow-1h', 'flow-10min', 'rain-10min']
    assert sorted((k, r) for k, r, *_ in adapter.fetches) == [
        ('flow', 'A'),
        ('flow', 'B'),
        ('flow', 'C'),
        ('rain', 'R'),
    ]


# --- review round hilltop-code-p2 ------------------------------------------------------------------------------


def _store(pub, cfg):
    t, refs, v, q = _read(pub, cfg)
    return {(r, str(t[j])): (v[i, j], q[i, j]) for i, r in enumerate(refs) for j in range(t.size)
            if not (np.isnan(v[i, j]) and np.isnan(q[i, j]))}  # fmt: skip


def test_updates_reproduce_a_single_build_across_long_outages(tmp_path):
    # a 10-h rain outage and a 3-h flow outage inside the run (both arms; the sum's window-start marking)
    config, adapter = make_config(), FakeAdapter()
    for key, ref, a, b in (('rain', 'R', '2026-11-18T02:00', '2026-11-18T12:00'),
                           ('flow', 'A', '2026-11-18T05:05', '2026-11-18T08:05')):  # fmt: skip
        t, v, q = adapter.data[(key, ref)]
        keep = (t < np.datetime64(a, 'us')) | (t >= np.datetime64(b, 'us'))
        adapter.data[(key, ref)] = (t[keep], v[keep], q[keep])
    pub = runner.LocalPublisher(tmp_path)
    created = np.datetime64('2026-11-17T03:17', 'us')
    adapter.now = created
    for name in config.DATASETS:
        runner.create(config, adapter, pub, name, now=created)
    # a dataset whose only station is out fails its run loudly (the zero-data guard), as designed
    _runs(adapter, config, pub, created + np.timedelta64(43, 'm'), 34, allow_failures=True)
    start_pub = runner._floor_hour(created) - np.timedelta64(7 * 24, 'h')
    for name, cfg in config.DATASETS.items():
        ref_pub = _single_build(tmp_path, config, adapter, name, start_pub, start_pub - np.timedelta64(2, 'h'))
        assert _store(pub, cfg) == _store(ref_pub, cfg), name


def _whole_backfill(tmp_path, sub, config, adapter, name):
    pub = runner.LocalPublisher(tmp_path / sub)  # creates the directory (0.11.2)
    runner.create(config, adapter, pub, name, now=adapter.now)
    return pub


def test_dated_backfill_batches_meet_without_a_seam(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    adapter.now = np.datetime64('2026-11-20T03:00', 'us')
    for name in ('flow-1h', 'rain-1h'):
        cfg = config.DATASETS[name]
        refs = sorted(adapter.stations(cfg['series']))
        one = _whole_backfill(tmp_path, f'one-{name}', config, adapter, name)
        runner.backfill(config, adapter, one, name, refs, end=adapter.now)
        two = _whole_backfill(tmp_path, f'two-{name}', config, adapter, name)
        runner.backfill(config, adapter, two, name, refs, end='2026-10-20T00:00:30')  # mid-interval seam
        runner.backfill(config, adapter, two, name, refs, start='2026-10-20T00:00:30', end=adapter.now)
        assert _store(one, cfg) == _store(two, cfg), name


def test_a_dated_backfill_stores_whole_intervals_only(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    adapter.now = np.datetime64('2026-11-20T03:00', 'us')
    cfg = config.DATASETS['flow-1h']
    whole = _whole_backfill(tmp_path, 'whole', config, adapter, 'flow-1h')
    runner.backfill(config, adapter, whole, 'flow-1h', ['A'], end=adapter.now)
    part = _whole_backfill(tmp_path, 'part', config, adapter, 'flow-1h')
    runner.backfill(config, adapter, part, 'flow-1h', ['A'], start='2026-11-01T03:15', end='2026-11-08T07:45')
    w, p = _store(whole, cfg), _store(part, cfg)
    hist = {k: x for k, x in p.items() if k[0] == 'A' and k[1] < '2026-11-13'}
    assert min(k[1] for k in hist) == '2026-11-01T03:00:00.000000'  # whole: the head start reads before 03:15
    assert max(k[1] for k in hist) == '2026-11-08T06:00:00.000000'  # 07:00 runs past 07:45's end: not stored
    assert all(w[k] == x for k, x in hist.items())


def test_backfill_codes_are_strict(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, adapter, pub, 'rain-1h', now=T_END)
    t, v, q = adapter.data[('rain', 'R')]
    q = q.copy()
    q[100] = 250.0  # unranked
    adapter.data[('rain', 'R')] = (t, v, q)
    with pytest.raises(ValueError, match='not in NEMS_RANK'):
        runner.backfill(config, adapter, pub, 'rain-1h', ['R'], end=T_END)


def test_a_confirmed_start_is_honoured_by_create_update_and_backfill(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    config.DATASETS['rain-10min']['stations'] = {'R': {'start': '2026-11-19T00:05'}}
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, adapter, pub, 'rain-10min', now=T_END)
    runner.update(config, adapter, pub, now=T_END)
    stored = _store(pub, config.DATASETS['rain-10min'])
    assert min(k[1] for k in stored) == '2026-11-19T00:10:00.000000'  # the first whole interval after 00:05
    res = runner.backfill(
        config, adapter, pub, 'rain-10min', ['R'], start='2026-11-01', end=T_END
    )  # --start is earlier
    assert res['report']['prepended_steps'] == 0  # the table's start wins: nothing before it is read


def test_a_failed_daily_check_skips_the_check_not_the_run(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    runner.create_all(config, adapter, pub, now=T_END - np.timedelta64(1, 'D'))

    def boom(*_a):
        msg = 'Read timed out'
        raise ConnectionError(msg)

    adapter.check = boom
    assert runner.update(config, adapter, pub, now=np.datetime64('2026-11-20T12:20', 'us')) == []


def test_a_refused_site_is_reported_and_a_vanished_table_station_warned(tmp_path, monkeypatch, caplog):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    runner.create_all(config, adapter, pub, now=T_END - np.timedelta64(1, 'D'))
    alarms = []
    monkeypatch.setattr(runner, '_alarm', lambda name, ref, msg: alarms.append((name, ref, msg)))
    adapter.refused = {('flow', 'B'): 'units changed'}
    config.DATASETS['flow-10min']['stations']['Z'] = {}  # a table station the site list no longer has
    runner.update(config, adapter, pub, now=np.datetime64('2026-11-20T12:20', 'us'))
    assert alarms == [('check:flow', 'B', 'refused by the measurement check: units changed')]
    assert "flow-10min: station table refs no longer usable in the site list: ['Z']" in caplog.text


def test_the_mean_alarm_compares_with_the_dataset_interval(tmp_path, monkeypatch):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    runner.create_all(config, adapter, pub, now=T_END - np.timedelta64(1, 'D'))
    alarms = []
    monkeypatch.setattr(runner, '_alarm', lambda name, ref, _msg: alarms.append((name, ref)))
    t, v, q = adapter.data[('flow', 'A')]
    adapter.data[('flow', 'A')] = (t[::2], v[::2], q[::2])  # 5 -> 10 min: still fits the 10-min mean
    runner.update(config, adapter, pub, now=T_END)
    assert alarms == []


def test_a_success_resets_the_run_of_fetch_failures():
    adapter = FakeAdapter()
    real = adapter.fetch
    calls = []

    def flaky(key, ref, start, end):
        calls.append(ref)
        if len(calls) in (1, 2, 4, 5):
            msg = 'flaky'
            raise ConnectionError(msg)
        return real(key, ref, start, end)

    adapter.fetch = flaky
    f = runner.Fetcher(adapter)
    for ref in 'ABCDE':  # fail, fail, ok, fail, fail: never three in a row
        f.get('flow', ref, T_END - np.timedelta64(1, 'h'), T_END)
    assert f.failures == 2


def test_a_run_of_fetch_failures_stops_after_three_attempts(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    runner.create_all(config, adapter, pub, now=T_END)
    calls = []

    def boom(key, ref, *_a):
        calls.append((key, ref))
        msg = 'server down'
        raise ConnectionError(msg)

    adapter.fetch = boom
    runner.update(config, adapter, pub, now=T_END)
    assert len(calls) == runner.STOP_AFTER_FAILURES


def test_the_lease_reaches_every_update_session(tmp_path):
    config, adapter = make_config(LOCK_LEASE=1234), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    runner.create_all(config, adapter, pub, now=T_END - np.timedelta64(1, 'D'))
    leases = []
    real = pub.update

    def update(cfg, stations, series, **kw):
        leases.append(kw.get('lease'))
        return real(cfg, stations, series, **kw)

    pub.update = update
    runner.update(config, adapter, pub, now=T_END)
    assert leases and set(leases) == {1234}


def test_a_hole_that_the_window_pushes_past_the_deep_sweep_raises(tmp_path):
    # 165 h of hole + a 6-h window > 168 h: healing it would need more than the deep sweep
    config, adapter = make_config(), FakeAdapter()
    config.DATASETS = {'flow-1h': config.DATASETS['flow-1h']}
    pub = runner.LocalPublisher(tmp_path)
    created = np.datetime64('2026-11-01T03:00', 'us')
    adapter.now = created
    runner.create(config, adapter, pub, 'flow-1h', now=created)
    later = created + np.timedelta64(172, 'h')
    adapter.now = later
    assert runner.update(config, adapter, pub, now=later) == ['flow-1h']


def test_the_horizon_guard_is_wired_into_the_update(tmp_path, monkeypatch):
    config, adapter = make_config(), FakeAdapter()
    config.DATASETS = {'flow-1h': config.DATASETS['flow-1h']}
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, adapter, pub, 'flow-1h', now=T_END - np.timedelta64(1, 'D'))
    monkeypatch.setattr(runner, '_trim', lambda vals, _lo, _hi=None: vals)  # a trim bug lets old outputs through
    adapter.fetch = lambda key, ref, _a, end: FakeAdapter.fetch(adapter, key, ref, T_BEGIN, end)
    assert runner.update(config, adapter, pub, now=T_END) == ['flow-1h']


def test_main_never_reports_a_local_run_to_sentry(tmp_path, monkeypatch):
    toml = tmp_path / 'member.toml'
    toml.write_text('[member]\n[sentry]\ndsn = "https://key@example.invalid/1"\n')
    monkeypatch.setenv('ENVLIB_MEMBER_TOML', str(toml))
    dsns = []
    monkeypatch.setattr(runner.sentry_sdk, 'init', lambda dsn=None, **_k: dsns.append(dsn))
    config = make_config(MEMBER_TOML=str(toml))
    monkeypatch.setattr(runner, '_now', lambda: T_END)  # the fake's data end
    assert runner.main(config, FakeAdapter, ['create', '--local', str(tmp_path)]) == 0
    monkeypatch.setattr(runner, 'CommonsPublisher', lambda *_a, **_k: runner.LocalPublisher(tmp_path))
    monkeypatch.setattr(runner, '_load_toml', lambda _env, _default, _section: ({}, {'sentry': {'dsn': 'D'}}))
    monkeypatch.setattr(runner, 'update', lambda *_a, **_k: [])
    assert runner.main(config, FakeAdapter, ['update']) == 0
    assert dsns == [None, 'D']


def test_commons_publisher_builds_member_and_catalogue_connections():
    creds = {'access_key_id': 'k', 'access_key': 's', 'bucket': 'b', 'endpoint_url': 'https://e.invalid'}
    pub = runner.CommonsPublisher(dict(creds, db_key='envlib/commons/catalogue'),
                                  dict(creds, bucket='gdc', db_key='envlib/gdc', db_url='https://u.invalid/envlib/gdc'),
                                  'workdir')  # fmt: skip
    m = pub._member({'member_key': 'gdc-streamflow'}).to_dict()
    assert (m['bucket'], m['db_key'], m['db_url']) == ('gdc', 'envlib/gdc/gdc-streamflow',
                                                       'https://u.invalid/envlib/gdc/gdc-streamflow')  # fmt: skip
    c = pub._cat_conn().to_dict()
    assert (c['bucket'], c['db_key']) == ('b', 'envlib/commons/catalogue')
    assert pub._work({'member_key': 'gdc-streamflow'}) == 'workdir/gdc-streamflow.cfdb'


def test_an_unranked_code_does_not_fail_a_scheduled_update(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    config.DATASETS = {'rain-10min': config.DATASETS['rain-10min']}
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, adapter, pub, 'rain-10min', now=T_END - np.timedelta64(1, 'D'))
    t, v, q = adapter.data[('rain', 'R')]
    q = q.copy()
    q[-30] = 250.0  # unranked, inside the next update's window
    adapter.data[('rain', 'R')] = (t, v, q)
    assert runner.update(config, adapter, pub, now=T_END) == []


def test_the_heal_pass_raises_no_second_alarm(tmp_path, monkeypatch):
    config, adapter = make_config(), FakeAdapter()
    config.DATASETS = {'flow-10min': config.DATASETS['flow-10min']}
    pub = runner.LocalPublisher(tmp_path)
    created = np.datetime64('2026-11-10T03:00', 'us')
    adapter.now = created
    runner.create(config, adapter, pub, 'flow-10min', now=created)
    t, v, q = adapter.data[('flow', 'A')]
    adapter.data[('flow', 'A')] = (t[::3], v[::3], q[::3])  # coarser than the dataset: alarms
    alarms = []
    monkeypatch.setattr(runner, '_alarm', lambda name, ref, _msg: alarms.append((name, ref)))
    later = created + np.timedelta64(2, 'D') + np.timedelta64(20, 'm')  # a 2-day hole: the run heals
    adapter.now = later
    assert runner.update(config, adapter, pub, now=later) == []
    assert alarms == [('flow-10min', 'A')]


def test_the_fetcher_itself_stops_after_a_run_of_failures():
    adapter = FakeAdapter()

    def boom(*_a):
        msg = 'server down'
        raise ConnectionError(msg)

    adapter.fetch = boom
    f = runner.Fetcher(adapter)
    for ref in 'AB':
        assert f.get('flow', ref, T_END, T_END) is None
    with pytest.raises(RuntimeError, match='3 sites failed in a row'):
        f.get('flow', 'C', T_END, T_END)


def test_a_start_inside_an_interval_never_stores_its_partial_mean(tmp_path):
    # B logs every minute: from 00:01 the 00:00 interval is 90 % covered, enough for the coverage rule
    config, adapter = make_config(), FakeAdapter()
    config.DATASETS['flow-10min']['stations'] = {'B': {'start': '2026-11-19T00:01'}}
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, adapter, pub, 'flow-10min', now=T_END)
    stored = _store(pub, config.DATASETS['flow-10min'])
    assert min(k[1] for k in stored) == '2026-11-19T00:10:00.000000'


def test_rain_after_an_outage_longer_than_the_window_is_kept_without_a_deep_sweep(tmp_path, monkeypatch):
    # the first window that sees the gauge again opens inside the outage: its first reading is kept only
    # because the slots are marked from the window's start (both arms: the sum's window-start marking).
    # A second gauge keeps the dataset's axis moving, so no heal refetches the week (as in production).
    config, adapter = make_config(), FakeAdapter()
    config.DATASETS = {k: config.DATASETS[k] for k in ('rain-1h', 'rain-10min')}
    config.DATASETS['rain-10min']['stations'] = {'R': {}, 'R2': {}}
    config.SLOTS = {'flow': {}, 'rain': {'R': 60, 'R2': 60}}
    monkeypatch.setitem(STN, 'R2', (177.5, -38.1, 'Second gauge'))
    adapter.data[('rain', 'R2')] = _rain()
    t, v, q = adapter.data[('rain', 'R')]
    v = np.full(t.size, 0.2)  # wet every minute, so the first reading after the outage carries rain
    # back at 00:01, so the hour (00:00, 01:00] is fully covered and its first reading is the window's first
    keep = (t < np.datetime64('2026-11-17T14:00', 'us')) | (t > np.datetime64('2026-11-18T00:00', 'us'))
    adapter.data[('rain', 'R')] = (t[keep], v[keep], q[keep])
    pub = runner.LocalPublisher(tmp_path)
    created = np.datetime64('2026-11-17T13:17', 'us')  # after the 12 UTC sweep; the runs end before the next
    adapter.now = created
    for name in config.DATASETS:
        runner.create(config, adapter, pub, name, now=created)
    _runs(adapter, config, pub, created + np.timedelta64(43, 'm'), 19)
    start_pub = runner._floor_hour(created) - np.timedelta64(7 * 24, 'h')
    before_outage = {'rain-1h': '2026-11-17T13:00:00.000000', 'rain-10min': '2026-11-17T13:50:00.000000'}
    for name, cfg in config.DATASETS.items():
        ref_pub = _single_build(tmp_path, config, adapter, name, start_pub, start_pub - np.timedelta64(2, 'h'))
        a, b = _store(pub, cfg), _store(ref_pub, cfg)
        # the one accepted difference (plan fenz-plan-1, F4b): the runs never store the last, partial interval
        # before an outage longer than their window, because no run sees a reading at or after its end. A
        # single build over the whole period stores it (its coverage passes). Everything else is identical.
        assert sorted(set(b) - set(a)) == [('R', before_outage[name])], name
        assert {k: b[k] for k in a} == a, name


def test_the_backfill_command_needs_an_end(tmp_path, monkeypatch, capsys):
    toml = tmp_path / 'member.toml'
    toml.write_text('[member]\n')
    monkeypatch.setenv('ENVLIB_MEMBER_TOML', str(toml))
    monkeypatch.setattr(runner.sentry_sdk, 'init', lambda **_k: None)
    config = make_config(MEMBER_TOML=str(toml))
    with pytest.raises(SystemExit):
        runner.main(config, FakeAdapter, ['backfill', '--local', str(tmp_path), '--dataset', 'flow-1h', '--stations',
                                          'A'])  # fmt: skip
    assert 'backfill needs --end' in capsys.readouterr().err


def test_the_as_given_backfill_command_needs_an_end_too(tmp_path, monkeypatch, capsys):
    toml = tmp_path / 'member.toml'
    toml.write_text('[member]\n')
    monkeypatch.setenv('ENVLIB_MEMBER_TOML', str(toml))
    monkeypatch.setattr(runner.sentry_sdk, 'init', lambda **_k: None)
    config = make_config(MEMBER_TOML=str(toml))
    with pytest.raises(SystemExit):
        runner.main(config, FakeAdapter, ['backfill', '--as-given', '--local', str(tmp_path), '--dataset', 'flow-1h',
                                          '--stations', 'A'])  # fmt: skip
    assert 'backfill needs --end' in capsys.readouterr().err
