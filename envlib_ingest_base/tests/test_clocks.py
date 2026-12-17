"""Per-site logger clocks (0.14.0; review wcrc-clocks-plan-1): ``site_clocks``, ``site_times``, and the adapter's fetch,
record, check and future rule, against the suite's fake Hilltop server (server-local NZST stamps).

WCRC's case: the server is NZST, and five loggers keep NZ local time (NZDT in summer), so their stamps run an hour
ahead of the server's offset for half the year."""

import types

import numpy as np
import pytest
from hilltoppy import mountain_top, web_service

from envlib_ingest_base import hilltop, hilltop_council, runner
from envlib_ingest_base.tests.test_hilltop import KAN, NZST, SERIES, FakeHilltop, five_min_local


@pytest.fixture
def fake(monkeypatch):
    f = FakeHilltop()
    monkeypatch.setattr(web_service, 'get_hilltop_xml', f)
    monkeypatch.setattr(mountain_top, 'get_hilltop_xml', f)
    return f


@pytest.fixture
def src(fake):  # noqa: ARG001 - the fake must be installed first
    return hilltop.HilltopSource('http://hilltop.example/', 'data.hts')

H = np.timedelta64(1, 'h')
US = 'datetime64[us]'
NAT = np.datetime64('NaT', 'us')
NOW = np.datetime64('2026-12-10T03:00', 'us')  # 16:00 NZDT


def _nominal(local):
    """Nominal UTC (the fetch's and the cache's): the server stamp minus the server's +12:00."""
    return (np.asarray(local).astype('datetime64[s]') - NZST).astype(US)


def _clocks(table):
    return hilltop.site_clocks(table, '+12:00')


# --- the table and the resolver ---------------------------------------------------------------------------------------


def test_a_fixed_offset_entry_moves_its_readings_and_leaves_earlier_ones():
    local = np.array(['2026-11-30T23:30', '2026-12-01T00:00', '2026-12-01T00:30'], 'datetime64[s]')
    out = hilltop.site_times(_clocks({'1': [('2026-12-01T00:00', '+13:00')]})['1'], '+12:00', _nominal(local))
    # before the entry: the server's offset; from the entry's stamp (inclusive): +13:00
    assert out.tolist() == (local.astype(US) - np.array([12, 13, 13]) * H).tolist()


def test_a_none_entry_drops_and_an_unlisted_site_is_unchanged():
    local = np.array(['2026-12-01T00:00', '2026-12-02T00:00'], 'datetime64[s]')
    out = hilltop.site_times(_clocks({'1': [('2026-12-01T12:00', None)]})['1'], '+12:00', _nominal(local))
    assert out[0] == _nominal(local)[0] and np.isnat(out[1])
    assert np.array_equal(hilltop.site_times([], '+12:00', _nominal(local)), _nominal(local))


def test_the_zone_converts_both_sides_of_each_change_and_drops_the_odd_hours():
    entries = _clocks({'1': [('2027-01-01T00:00', 'Pacific/Auckland')]})['1']
    # 2027-04-04: NZDT ends at 03:00 local, which becomes 02:00: 02:00-02:59 local happens twice (ambiguous)
    apr = np.arange(np.datetime64('2027-04-04T01:00'), np.datetime64('2027-04-04T04:00'), np.timedelta64(15, 'm'))
    out = hilltop.site_times(entries, '+12:00', _nominal(apr))
    want = [NAT if str(x)[11:13] == '02' else x.astype(US) - (13 if str(x)[11:13] < '02' else 12) * H for x in apr]
    assert [str(a) for a in out] == [str(w) for w in want]
    # 2027-09-26: NZDT starts at 02:00 local, which becomes 03:00: 02:00-02:59 local never happens
    sep = np.arange(np.datetime64('2027-09-26T01:00'), np.datetime64('2027-09-26T04:00'), np.timedelta64(15, 'm'))
    out = hilltop.site_times(entries, '+12:00', _nominal(sep))
    want = [NAT if str(x)[11:13] == '02' else x.astype(US) - (12 if str(x)[11:13] < '02' else 13) * H for x in sep]
    assert [str(a) for a in out] == [str(w) for w in want]


@pytest.mark.parametrize(('table', 'match'), [
    ({'1': [('2026-12-01', 'Pacific/Chatham')]}, 'neither'),
    ({'1': [('2026-12-01', '+17:00')]}, 'more than 3 h'),
    ({'1': [('2026-12-02', '+13:00'), ('2026-12-01', '+12:00')]}, 'must increase'),
    ({'1': []}, 'non-empty'),
    ({'1': ('2026-12-01', '+13:00')}, 'non-empty'),
    ({'1': [('2026-12-01T00:00+12:00', '+13:00')]}, 'without a zone'),
    ({'1': [(None, '+13:00')]}, 'without a zone'),
    ({'1': [('', '+13:00')]}, 'without a zone'),
    ({'1': [('NaT', '+13:00')]}, 'without a zone'),
])  # fmt: skip
def test_a_malformed_table_is_refused(table, match):
    with pytest.raises(ValueError, match=match):
        _clocks(table)


def test_the_adapter_refuses_a_malformed_table_at_construction(src):
    with pytest.raises(ValueError, match='neither'):
        hilltop.HilltopAdapter(src, SERIES, clocks={'423': [('2026-12-01', 'NZDT')]})


# --- fetch and record ------------------------------------------------------------------------------------------------


def _ahead_site(fake, local_from, local_to, clock):
    """Kanakanaia's flow every 5 min, server-local stamps; the site on ``clock`` from 2026-11-01."""
    t_local = five_min_local(local_from, local_to)
    fake.series[(KAN, 'Flow')] = (t_local, np.arange(t_local.size, dtype=float), np.full(t_local.size, 100.0))
    return t_local, {'423': [('2026-11-01T00:00', clock)]}


@pytest.mark.parametrize('clock', ['Pacific/Auckland', '+13:00', '+11:00'])
def test_fetch_and_record_agree_and_cover_the_window(src, fake, tmp_path, clock):
    t_local, clocks = _ahead_site(fake, '2026-12-10T08:00', '2026-12-10T16:00', clock)
    ad = hilltop.HilltopAdapter(src, SERIES, clocks=clocks, cache_dir=tmp_path)
    ad.stations('flow')
    shift = {'Pacific/Auckland': 13, '+13:00': 13, '+11:00': 11}[clock] * H  # December: NZDT
    true = t_local.astype(US) - shift
    start, end = true[0] + 30 * np.timedelta64(1, 'm'), true[-1] - 30 * np.timedelta64(1, 'm')  # edges cut the shift
    now = true[-1] + H
    t, v, _q = ad.fetch('flow', '423', start, end, now=now)
    want = (true >= start) & (true <= end)
    assert np.array_equal(t, true[want]) and np.array_equal(v, np.arange(t_local.size)[want])
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    hilltop.cache_record(src, '423', ad._rows['flow']['423'], row, tmp_path, start=np.datetime64('2026-12-09'),
                         end=np.datetime64('2026-12-11'), now=now)  # fmt: skip
    tr, vr, _qr = ad.record('flow', '423', start=start, end=end)
    assert np.array_equal(tr, t) and np.array_equal(vr, v)
    assert ad.drain_alarms() == []


def test_the_cache_holds_an_ahead_sites_newest_hour(src, fake, tmp_path):
    """The cache's window reaches past now (`REQUEST_AHEAD`), so a site stamping an hour ahead of the server's offset
    has its newest hour cached, and `record` returns it on its true time."""
    now = NOW  # 16:00 NZDT: the logger has stamped up to 16:00 local
    t_local, clocks = _ahead_site(fake, '2026-12-10T08:00', '2026-12-10T16:00', 'Pacific/Auckland')
    ad = hilltop.HilltopAdapter(src, SERIES, clocks=clocks, cache_dir=tmp_path)
    ad.stations('flow')
    row = src.measurement(KAN, 'Flow', variable='streamflow', statistic='point')
    row = dict(row, To=str(t_local[-1]))  # the MeasurementList's To: the newest stamp, server time
    hilltop.cache_record(src, '423', ad._rows['flow']['423'], row, tmp_path, start=np.datetime64('2026-12-09'),
                         now=now)  # fmt: skip
    t, _v, _q = ad.record('flow', '423', end=now)
    assert t[-1] == now  # without the window past now, the cache would end at 15:00 NZDT (an hour short)


# --- the future rule and the alarm -----------------------------------------------------------------------------------


def _fixed_site(fake, ahead_min, value=1.0):
    """A site on the server's own clock, its last reading stamped ``ahead_min`` after now."""
    now = NOW
    t_local = five_min_local('2026-12-10T12:00', '2026-12-10T15:00')
    v = np.full(t_local.size, value)
    t_local = np.append(t_local, (now + NZST + ahead_min * np.timedelta64(1, 'm')).astype('datetime64[s]'))
    v = np.append(v, value)
    fake.series[(KAN, 'Flow')] = (t_local, v, None)
    return now


RAIN = {'rain': {'measurement': 'Flow', 'variable': 'precipitation', 'statistic': 'sum', 'units': 'mm',
                 'logging': 'events', 'max_gap': '3h'}}  # fmt: skip


def test_a_reading_in_the_future_withholds_the_site_and_alarms(src, fake):
    now = _fixed_site(fake, 30)
    ad = hilltop.HilltopAdapter(src, SERIES)
    ad.stations('flow')
    t, _v, _q = ad.fetch('flow', '423', now - 3 * H, now, now=now)
    assert t.size == 0  # withheld: not the readings before now either
    alarms = ad.drain_alarms()
    assert [a[:2] for a in alarms] == [('clock:flow', '423')] and 'runs ahead' in alarms[0][2]


def test_a_reading_within_the_tolerance_is_not_a_future_one(src, fake):
    now = _fixed_site(fake, 5)
    ad = hilltop.HilltopAdapter(src, SERIES)
    ad.stations('flow')
    t, _v, _q = ad.fetch('flow', '423', now - 3 * H, now, now=now)
    assert t.size and ad.drain_alarms() == []


def test_an_early_heartbeat_at_a_named_site_is_only_dropped(src, fake):
    now = _fixed_site(fake, 40, value=0.0)
    ad = hilltop.HilltopAdapter(src, RAIN, early_heartbeats=['423'])
    ad.stations('rain')
    t, _v, _q = ad.fetch('rain', '423', now - 3 * H, now, now=now)
    assert t.size and t[-1] <= now and ad.drain_alarms() == []


def test_a_future_zero_at_an_unnamed_rain_gauge_withholds(src, fake):
    """Review wcrc-clocks-code-1, finding 4: an exemption for every event series hid a gauge an hour ahead."""
    now = _fixed_site(fake, 40, value=0.0)
    ad = hilltop.HilltopAdapter(src, RAIN)
    ad.stations('rain')
    t, _v, _q = ad.fetch('rain', '423', now - 3 * H, now, now=now)
    assert t.size == 0 and [a[0] for a in ad.drain_alarms()] == ['clock:rain']


def test_a_future_tip_beside_a_future_zero_withholds_a_named_site(src, fake):
    now = _fixed_site(fake, 40, value=0.0)
    t_local, v, _q = fake.series[(KAN, 'Flow')]
    fake.series[(KAN, 'Flow')] = (np.append(t_local, t_local[-1] + np.timedelta64(5, 'm')), np.append(v, 0.5), None)
    ad = hilltop.HilltopAdapter(src, RAIN, early_heartbeats=['423'])
    ad.stations('rain')
    t, _v, _q = ad.fetch('rain', '423', now - 3 * H, now, now=now)
    assert t.size == 0 and [a[0] for a in ad.drain_alarms()] == ['clock:rain']


def test_a_future_tip_on_an_event_series_withholds(src, fake):
    now = _fixed_site(fake, 40, value=0.5)
    ad = hilltop.HilltopAdapter(src, RAIN)
    ad.stations('rain')
    t, _v, _q = ad.fetch('rain', '423', now - 3 * H, now, now=now)
    assert t.size == 0 and [a[0] for a in ad.drain_alarms()] == ['clock:rain']


def test_a_future_zero_on_a_slot_series_withholds(src, fake):
    now = _fixed_site(fake, 40, value=0.0)
    ad = hilltop.HilltopAdapter(src, SERIES)
    ad.stations('flow')
    t, _v, _q = ad.fetch('flow', '423', now - 3 * H, now, now=now)
    assert t.size == 0 and [a[0] for a in ad.drain_alarms()] == ['clock:flow']


def test_check_alarms_on_a_last_reading_in_the_future(src, fake):
    """The MeasurementList fixture's flow `To` is 2026-11-28T15:30 NZST (03:30 UTC). At 03:00 UTC it is ahead; with
    the site on +13:00 it is not (02:30 UTC). No data request: `check` reads only the MeasurementList."""
    ad = hilltop.HilltopAdapter(src, SERIES)
    ad.stations('flow')
    assert ad.check('flow', ['423'], now='2026-11-28T03:00') == {}
    assert [a[:2] for a in ad.drain_alarms()] == [('clock:flow', '423')]
    ad13 = hilltop.HilltopAdapter(src, SERIES, clocks={'423': [('2026-11-01', '+13:00')]})
    ad13.stations('flow')
    ad13.check('flow', ['423'], now='2026-11-28T03:00')
    assert ad13.drain_alarms() == []
    assert not [r for r in fake.requests if r['Request'] == 'GetData']


def test_check_logs_a_stray_reading_years_ahead_without_an_alarm(src, caplog):
    """ES's Waikaka Stream at Gore serves one reading at 2050-01-01: no clock leads by days, so `check` logs it and
    raises nothing. The fixture's `To` (03:30 UTC on 2026-11-28) is two days after this `now`."""
    ad = hilltop.HilltopAdapter(src, SERIES)
    ad.stations('flow')
    with caplog.at_level('INFO', logger=hilltop.logger.name):
        ad.check('flow', ['423'], now='2026-11-26T03:00')
    assert ad.drain_alarms() == []
    assert any('a stray reading' in r.getMessage() for r in caplog.records)


def test_check_does_not_alarm_on_a_named_heartbeat_site(src, fake):
    """The fixture's datasource is made Incremental, so the rain series is not refused before the clock test; an
    unnamed site with the same future `To` alarms (the control), a named one does not."""
    fake.measurement_list = (fake.measurement_list.replace('<Interpolation>Instant</Interpolation>',
                                                           '<Interpolation>Incremental</Interpolation>', 1)
                             .replace('<Units>cumecs</Units>', '<Units>mm</Units>'))  # fmt: skip
    clock_alarms = []
    for named in ([], ['423']):
        ad = hilltop.HilltopAdapter(src, RAIN, early_heartbeats=named)
        ad.stations('rain')
        ad.check('rain', ['423'], now='2026-11-28T03:00')
        clock_alarms.append([a[:2] for a in ad.drain_alarms() if a[0].startswith('clock:')])
    assert clock_alarms == [[('clock:rain', '423')], []]


def test_record_ignores_early_heartbeats_only_at_a_named_site(src, fake, tmp_path):
    _fixed_site(fake, 40, value=0.0)  # a zero heartbeat stamped 40 min after the cache's fetch
    row = dict(src.measurement(KAN, 'Flow', variable='streamflow', statistic='point'), To='2026-12-10T15:40:00')
    named = hilltop.HilltopAdapter(src, RAIN, cache_dir=tmp_path, early_heartbeats=['423'])
    named.stations('rain')
    hilltop.cache_record(src, '423', named._rows['rain']['423'], row, tmp_path, start=np.datetime64('2026-12-10'),
                         now=NOW)  # fmt: skip
    assert named.record('rain', '423')[0].size
    unnamed = hilltop.HilltopAdapter(src, RAIN, cache_dir=tmp_path)
    unnamed.stations('rain')
    with pytest.raises(hilltop.SiteRefused, match='runs ahead'):
        unnamed.record('rain', '423')


def test_record_refuses_a_site_cached_ahead_of_its_fetch(src, fake, tmp_path):
    """Review wcrc-clocks-code-1, finding 3: a backfill reads `record`, which had no future rule. The site runs an hour
    ahead with no table entry, so its cached readings were stamped up to an hour after the piece was fetched."""
    t_local, _clocks = _ahead_site(fake, '2026-12-10T08:00', '2026-12-10T16:00', 'Pacific/Auckland')
    ad = hilltop.HilltopAdapter(src, SERIES, cache_dir=tmp_path)  # no table: the site is unlisted
    ad.stations('flow')
    row = dict(src.measurement(KAN, 'Flow', variable='streamflow', statistic='point'), To=str(t_local[-1]))
    hilltop.cache_record(src, '423', ad._rows['flow']['423'], row, tmp_path, start=np.datetime64('2026-12-09'),
                         now=NOW)  # fmt: skip
    with pytest.raises(hilltop.SiteRefused, match='runs ahead'):
        ad.record('flow', '423')
    assert [a[:2] for a in ad.drain_alarms()] == [('clock:flow', '423')]
    listed = hilltop.HilltopAdapter(src, SERIES, cache_dir=tmp_path, clocks=_clocks)
    listed.stations('flow')
    assert listed.record('flow', '423')[0].size  # with the table, the same cache is read


def test_make_adapter_passes_the_table_and_the_named_heartbeats(fake):  # noqa: ARG001 - the fake server
    """Review wcrc-clocks-code-1, finding 5: deleting the wiring passed every test."""
    config = types.SimpleNamespace(BASE_URL='http://hilltop.example/', HTS='data.hts', UTC_OFFSET='+12:00',
                                   SERIES=SERIES, usable=lambda _s, _r: True, CACHE_DIR=None,
                                   SITE_CLOCKS={'423': [('2026-11-01T00:00', '+13:00')]},
                                   EARLY_HEARTBEATS=('1652',))  # fmt: skip
    ad = hilltop_council.make_adapter(config)
    assert list(ad.clocks) == ['423'] and ad.early_heartbeats == {'1652'}


def test_the_cache_commands_window_reaches_past_now():
    """The `cache` command passes its own end (`_window`), not `cache_record`'s default."""
    now = np.datetime64('2026-12-10T03:00', 'us')
    m = {'From': '2026-10-01T00:00:00', 'To': '2026-12-10T16:00:00'}  # an hour ahead of now, server time
    _start, end = hilltop_council._window(m, NZST, now, None)
    assert end == np.datetime64('2026-12-10T04:00', 'us')  # To in nominal UTC, beyond now


def test_an_unlisted_clock_siteid_is_a_config_problem(src):
    ad = hilltop.HilltopAdapter(src, SERIES, clocks={'423': [('2026-11-01', '+13:00')],
                                                     '999': [('2026-11-01', '+13:00')]})  # fmt: skip
    problems = ad.config_problems(next(iter(SERIES)))
    assert [p for p in problems if 'SITE_CLOCKS' in p] == ["SITE_CLOCKS names SiteID '999', which no SiteList of any "
                                                            'series lists']  # fmt: skip
    assert not [p for p in ad.config_problems('stage') if 'SITE_CLOCKS' in p]  # reported once


def test_the_runner_raises_alarms_queued_while_fetching(monkeypatch):
    raised = []
    monkeypatch.setattr(runner, '_alarm', lambda name, ref, _msg: raised.append((name, ref)))

    class Adapter:
        def __init__(self):
            self.queue = []

        def stations(self, _k):
            return {'423': {}}

        def drain_alarms(self):
            out, self.queue = self.queue, []
            return out

    ad = Adapter()
    monkeypatch.setattr(runner, '_update_dataset',
                        lambda *_a: ad.queue.append(('clock:flow', '423', 'ahead')))  # fmt: skip
    config = types.SimpleNamespace(DATASETS={'flow-1h': {'series': 'flow', 'metadata': {}}}, UPDATE_HOURS=6,
                                   DEEP_DAYS=7, DEEP_UTC_HOUR=12, LEAD_HOURS=3)  # fmt: skip
    assert runner.update(config, ad, publisher=None, now='2026-12-10T05:10') == []
    assert raised == [('clock:flow', '423')]
