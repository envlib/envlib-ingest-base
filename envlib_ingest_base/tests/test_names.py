"""A series that names several measurements (0.13.0, plan wcrc-names-plan-1): WCRC serves flow and stage under its
sensors' names (``Stage (bubbler 1)``, ``Stage (radar)``), several at some sites.

The sites follow WCRC's shapes on 2026-12-15: Arnold Rv @ Moana (703) lists bubbler 1 (dead since 2024), radar (live)
and plain Stage (dead); Inangahua Rv @ Landing (137) runs bubbler 1 and radar; Kokatahi (2051) runs radar only.
"""

import types

import numpy as np
import pytest

from envlib_ingest_base import hilltop, hilltop_assess, hilltop_council, runner
from envlib_ingest_base.hilltop import HilltopSource
from envlib_ingest_base.tests.test_hilltop import NZST, SERVER, fake  # noqa: F401 - fixture

B1, RAD, PLAIN = 'Stage (bubbler 1)', 'Stage (radar)', 'Stage'
NAMES = [B1, RAD, PLAIN]
SITES = {'703': 'Arnold Rv @ Moana', '137': 'Inangahua Rv @ Landing', '2051': 'Kokatahi Rv @ Middle Branch Rd'}
LISTS = {B1: ('703', '137'), RAD: ('703', '137', '2051'), PLAIN: ('703',)}
LIVE_TO, DEAD_TO = '2026-01-31T12:00:00', '2024-11-04T11:45:00'
TO = {('703', B1): DEAD_TO, ('703', RAD): LIVE_TO, ('703', PLAIN): '2024-10-29T11:45:00',
      ('137', B1): LIVE_TO, ('137', RAD): LIVE_TO, ('2051', RAD): LIVE_TO}  # fmt: skip
STAGE = {'measurement': NAMES, 'variable': 'gage_height', 'statistic': 'mean', 'units': 'mm'}
RECORD = {'stage': {'703': {'name': RAD, 'listed': NAMES}, '137': {'name': B1, 'listed': [B1, RAD]},
                    '2051': {'name': RAD, 'listed': [RAD]}}}  # fmt: skip


def _sitelist(sids, names=SITES):
    body = ''.join(f'<Site Name="{names[s]}"><Latitude>-42.{s}</Latitude><Longitude>171.{s}</Longitude>'
                   f'<SiteID>{s}</SiteID><DataLicense>CC BY 4.0</DataLicense></Site>' for s in sids)  # fmt: skip
    return f'<?xml version="1.0" ?><HilltopServer><Agency>T</Agency>{body}</HilltopServer>'


def _ds(meas, units, to):
    return (f'<DataSource Name="{meas} ds" Site="x"><NumItems>1</NumItems><TSType>StdSeries</TSType>'
            '<DataType>SimpleTimeSeries</DataType><Interpolation>Instant</Interpolation>'
            f'<From>2020-01-01T00:00:00</From><To>{to}</To><Measurement Name="{meas}"><Units>{units}</Units>'
            f'<Format>#.###</Format><RequestAs>{meas}</RequestAs><Item>1</Item></Measurement>'
            '</DataSource>')  # fmt: skip


def _mlist(sid, units='mm', to=None):
    to = to or {}
    body = ''.join(_ds(m, units, to.get(m, t)) for (s, m), t in TO.items() if s == sid)
    return f'<?xml version="1.0" ?><HilltopServer><Agency>T</Agency>{body}</HilltopServer>'


@pytest.fixture
def wcrc(fake):  # noqa: F811 - the imported fixture
    fake.sitelist = _sitelist(SITES)  # the list without a measurement: hilltop-py checks each site against it
    fake.sitelists = {m: _sitelist(sids) for m, sids in LISTS.items()}
    fake.measurement_lists = {SITES[s]: _mlist(s) for s in SITES}
    return fake


def _adapter(series=None, record=RECORD, **kw):
    return hilltop.HilltopAdapter(HilltopSource('http://hilltop.example/', 'data.hts'), series or {'stage': STAGE},
                                  usable=lambda _s, _r: True, measurements=record, **kw)  # fmt: skip


# --- the names and the resolver ----------------------------------------------------------------------------------


def test_series_names_take_a_name_a_list_or_an_entry_with_its_unit():
    assert hilltop.series_names({'measurement': 'Flow', 'variable': 'streamflow', 'units': 'cumecs'}) == [
        ('Flow', 'cumecs')]
    s = {'measurement': ['Flow', {'name': 'Flow [Small]', 'units': 'l/s'}], 'variable': 'streamflow',
         'units': 'm3/sec'}  # fmt: skip
    assert hilltop.series_names(s) == [('Flow', 'm3/sec'), ('Flow [Small]', 'l/s')]
    for bad, err in ((['Flow', 'flow'], ValueError), ([], ValueError), ([{'units': 'l/s'}], TypeError),
                     ([{'name': 'F', 'units': 'furlongs'}], ValueError)):  # fmt: skip
        with pytest.raises(err):
            hilltop.series_names(dict(s, measurement=bad))
    with pytest.raises(ValueError, match='not one of'):
        hilltop.site_measurements(dict(STAGE, site_measurements={'703': 'Stage (encoder)'}))
    assert hilltop.site_measurements(dict(STAGE, site_measurements={'703': 'stage (RADAR)'})) == {'703': RAD}


def test_resolve_takes_the_pin_then_the_first_active_name_then_the_first_listed():
    listed = {n: set(s) for n, s in LISTS.items()}
    active = {RAD: {'703', '137', '2051'}, B1: {'137'}}
    got, problems = hilltop.resolve(NAMES, {}, listed, active)
    assert problems == []
    assert {s: r['name'] for s, r in got.items()} == {'137': B1, '703': RAD, '2051': RAD}  # 703: bubbler 1 is dead
    assert got['703']['listed'] == NAMES and got['2051']['listed'] == [RAD]
    assert hilltop.resolve(NAMES, {}, listed, {})[0]['703']['name'] == B1  # nothing cached: the first listed
    pinned, _ = hilltop.resolve(NAMES, {'137': RAD}, listed, active)
    assert pinned['137']['name'] == RAD
    bad, problems = hilltop.resolve(NAMES, {'2051': B1}, listed, active)
    assert '2051' not in bad and "pinned to 'Stage (bubbler 1)', which does not list it" in problems[0]


# --- the adapter ---------------------------------------------------------------------------------------------------


def test_each_site_is_fetched_under_its_recorded_name(wcrc):
    adapter = _adapter()
    assert sorted(adapter.stations('stage')) == ['137', '2051', '703']
    assert adapter.drain_alarms() == []
    t_local = np.arange(np.datetime64('2026-01-01T12:00', 's'), np.datetime64('2026-01-01T12:30', 's'),
                        np.timedelta64(5, 'm'))  # fmt: skip
    for s, m in (('703', RAD), ('137', B1), ('703', B1)):
        wcrc.series[(SITES[s], m)] = (t_local, np.full(t_local.size, 1500.0 if m == RAD else 999.0), None)
    _t, v, _q = adapter.fetch('stage', '703', t_local[0] - NZST, t_local[-1] - NZST)
    assert v.tolist() == [1.5] * t_local.size  # radar, in mm -> m; bubbler 1 is listed first but is not recorded
    asked = [q['Measurement'] for q in wcrc.requests if q['Request'] == 'GetData']
    assert asked == [RAD]


@pytest.mark.usefixtures('wcrc')
def test_a_site_not_in_the_record_is_left_out_with_an_alarm():
    adapter = _adapter(record={'stage': {k: v for k, v in RECORD['stage'].items() if k != '2051'}})
    assert sorted(adapter.stations('stage')) == ['137', '703']
    ((name, ref, msg),) = adapter.drain_alarms()
    assert (name, ref) == ('name:stage', '2051') and 'not in the recorded choice' in msg
    assert adapter.drain_alarms() == []  # drained


def test_a_change_in_the_listing_alarms_and_the_recorded_name_stays(wcrc):
    wcrc.sitelists[PLAIN] = _sitelist(('703', '137'))  # a name newly lists Inangahua
    adapter = _adapter()
    assert sorted(adapter.stations('stage')) == ['137', '2051', '703']
    ((_n, ref, msg),) = adapter.drain_alarms()
    assert ref == '137' and 'a name was added, withdrawn or pinned' in msg
    assert adapter._row('stage', '137')['MeasurementName'] == B1


def test_a_site_its_recorded_name_no_longer_lists_is_left_out(wcrc):
    wcrc.sitelists[RAD] = _sitelist(('137', '2051'))
    adapter = _adapter()
    assert sorted(adapter.stations('stage')) == ['137', '2051']
    ((_n, ref, msg),) = adapter.drain_alarms()
    assert ref == '703' and 'no longer lists it' in msg


def test_an_empty_site_list_leaves_out_its_sites_and_is_a_config_problem(wcrc, tmp_path):
    # never read as 'no site serves it' (review wcrc-names-plan-1, finding 1), and never a stop of every dataset
    # (review wcrc-names-code-1, finding 3; Mike, 2026-12-15): the sites recorded under the name are left out with an
    # alarm, the others go on, `check` refuses (a config problem) and so does the cache command
    wcrc.sitelists[RAD] = _sitelist(())  # an <Error> reply parses the same way: no <Site>
    adapter = _adapter()
    # 703 is recorded under radar: left out, with an alarm; 137 keeps its recorded bubbler 1, with an alarm (its listing
    # changed); 2051 is listed under radar only, so no list holds it now (the config problem names the cause)
    assert sorted(adapter.stations('stage')) == ['137']
    assert sorted(a[1] for a in adapter.drain_alarms()) == ['137', '703']
    assert any("the 'Stage (radar)' SiteList has no sites" in p for p in adapter.config_problems('stage'))
    config = _council(tmp_path)
    with pytest.raises(hilltop.FetchError, match="'Stage \\(radar\\)' SiteList has no sites"):
        list(hilltop_council.cache_jobs(config, hilltop_council.make_adapter(config)))
    # a series with one name keeps 0.12's behaviour: no sites, no error, no problem
    one = _adapter(series={'stage': dict(STAGE, measurement=RAD)})
    assert one.stations('stage') == {} and one.config_problems('stage') == []


def test_an_update_raises_the_name_alarms_and_goes_on(wcrc, monkeypatch):
    # end to end through runner.update (review wcrc-names-code-1, finding 5: the helper alone was tested)
    wcrc.sitelists[RAD] = _sitelist(())
    raised, updated = [], []
    monkeypatch.setattr(runner, '_alarm', lambda name, ref, _msg: raised.append((name, ref)))
    monkeypatch.setattr(runner, '_update_dataset', lambda _c, name, _cfg, st, *_a: updated.append((name, sorted(st))))
    meta = {'aggregation_statistic': 'mean', 'frequency_interval': '1h'}
    config = types.SimpleNamespace(SERIES={'stage': STAGE},
                                   DATASETS={'stage-1h': {'series': 'stage', 'metadata': meta}},
                                   UPDATE_HOURS=6, DEEP_DAYS=7, DEEP_UTC_HOUR=12, LEAD_HOURS=3)  # fmt: skip
    failed = runner.update(config, _adapter(), publisher=None, now='2026-01-31T05:10')
    assert failed == []
    assert updated == [('stage-1h', ['137'])]
    assert ('name:stage', '703') in raised and ('name:stage', '137') in raised
    assert ('config', 'config') in raised  # the empty list, as a config problem


def test_record_reads_the_recorded_name(wcrc, tmp_path):
    # a backfill must read the cache of the sensor the site is fetched under (review wcrc-names-code-1, finding 5)
    src = HilltopSource('http://hilltop.example/', 'data.hts')
    rows, _ = src.sites(RAD)
    t = np.arange(np.datetime64('2026-01-01T12:00', 's'), np.datetime64('2026-01-01T13:00', 's'),
                  np.timedelta64(5, 'm'))  # fmt: skip
    for m, x in ((B1, 999.0), (RAD, 1500.0)):
        wcrc.series[(SITES['703'], m)] = (t, np.full(t.size, x), None)
        mrow = src.measurement(SITES['703'], m, variable='gage_height', statistic='mean')
        hilltop.cache_record(src, '703', rows['703'], mrow, tmp_path, start=np.datetime64('2026-01-01'),
                             end=np.datetime64('2026-01-02'), now='2026-02-01T00:00')  # fmt: skip
    _t, v, _q = _adapter(cache_dir=tmp_path).record('stage', '703')
    assert set(v.tolist()) == {1.5}  # radar, recorded for 703; bubbler 1 is listed first


def test_one_siteid_with_two_sites_across_lists_is_refused_at_a_usable_site(wcrc):
    wcrc.sitelists[RAD] = _sitelist(('703', '137', '2051'), dict(SITES, **{'137': 'Somewhere Else'}))
    with pytest.raises(ValueError, match="SiteID '137' is 'Inangahua Rv @ Landing' in one SiteList"):
        _adapter().stations('stage')


@pytest.mark.usefixtures('wcrc')
def test_a_pin_to_a_name_that_does_not_list_the_site_is_a_config_problem():
    adapter = _adapter(series={'stage': dict(STAGE, site_measurements={'2051': B1})})
    adapter.stations('stage')
    assert any("pinned to 'Stage (bubbler 1)', which does not list it" in p for p in adapter.config_problems('stage'))


# --- units ----------------------------------------------------------------------------------------------------------


def test_a_name_in_its_own_unit_is_converted_by_that_unit(wcrc):
    flow = {'measurement': ['Flow (bubbler 1)', {'name': 'Flow [Small]', 'units': 'l/s'}], 'variable': 'streamflow',
            'statistic': 'mean', 'units': 'm3/sec'}  # fmt: skip
    wcrc.sitelists = {'Flow (bubbler 1)': _sitelist(('137',)), 'Flow [Small]': _sitelist(('2051',))}
    record = {'flow': {'137': {'name': 'Flow (bubbler 1)', 'listed': ['Flow (bubbler 1)']},
                       '2051': {'name': 'Flow [Small]', 'listed': ['Flow [Small]']}}}  # fmt: skip
    # served m3/s where config says m3/sec: the same factor, so the check accepts it (0.12 compared the strings)
    wcrc.measurement_lists = {SITES['137']: _mlist('137', 'm3/s').replace('Stage (bubbler 1)', 'Flow (bubbler 1)'),
                              SITES['2051']: _mlist('2051', 'l/s').replace(RAD, 'Flow [Small]')}  # fmt: skip
    adapter = _adapter(series={'flow': flow}, record=record)
    adapter.stations('flow')
    t_local = np.arange(np.datetime64('2026-01-01T12:00', 's'), np.datetime64('2026-01-01T12:20', 's'),
                        np.timedelta64(5, 'm'))  # fmt: skip
    wcrc.series[(SITES['2051'], 'Flow [Small]')] = (t_local, np.full(t_local.size, 115.0), None)
    _t, v, _q = adapter.fetch('flow', '2051', t_local[0] - NZST, t_local[-1] - NZST)
    assert v.tolist() == pytest.approx([0.115] * t_local.size)
    assert adapter.check('flow', ['137', '2051'], now='2026-01-31T00:00') == {}
    wcrc.measurement_lists[SITES['2051']] = _mlist('2051', 'm3/s').replace(RAD, 'Flow [Small]')
    refused = adapter.check('flow', ['2051'], now='2026-01-31T00:00')
    assert refused == {'2051': "units 'm3/s', config expects 'l/s'"}


# --- the daily check's alarm -----------------------------------------------------------------------------------------


@pytest.mark.usefixtures('wcrc')
def test_a_recorded_name_that_stopped_while_another_runs_alarms_and_stays():
    record = {'stage': dict(RECORD['stage'], **{'703': {'name': B1, 'listed': NAMES}})}  # recorded before b1 died
    adapter = _adapter(record=record)
    adapter.stations('stage')
    assert adapter.check('stage', ['703', '137', '2051'], now='2026-01-31T13:00') == {}  # nothing refused
    ((_n, ref, msg),) = adapter.drain_alarms()
    assert ref == '703' and "'Stage (bubbler 1)' has no reading since 2024-11-03T23:45" in msg and RAD in msg


def test_the_alarm_reads_to_in_server_time(wcrc):
    # Inangahua's bubbler 1 stopped at 11:00 NZST on the 30th (23:00 UTC on the 29th): 26 h before 01:00 UTC on the
    # 31st, so stale; read as UTC it would be 14 h old, inside the day
    wcrc.measurement_lists[SITES['137']] = _mlist('137', to={B1: '2026-01-30T11:00:00', RAD: '2026-01-31T12:00:00'})
    adapter = _adapter()
    adapter.stations('stage')
    adapter.check('stage', ['137'], now='2026-01-31T01:00')
    ((_n, ref, _msg),) = adapter.drain_alarms()
    assert ref == '137'


def test_a_recorded_name_missing_from_the_measurement_list_is_refused_and_alarms(wcrc):
    wcrc.measurement_lists[SITES['703']] = _mlist('2051')  # radar only: 703's recorded name is there, b1 is not
    record = {'stage': dict(RECORD['stage'], **{'703': {'name': B1, 'listed': NAMES}})}
    adapter = _adapter(record=record)
    adapter.stations('stage')
    refused = adapter.check('stage', ['703'], now='2026-01-31T13:00')
    assert list(refused) == ['703']
    assert [a[1] for a in adapter.drain_alarms()] == ['703']


def test_the_runner_raises_the_name_alarms_of_an_update(monkeypatch):
    raised = []
    monkeypatch.setattr(runner, '_alarm', lambda name, ref, _msg: raised.append((name, ref)))

    class Adapter:
        def drain_alarms(self):
            return [('name:stage', '2051', 'not in the recorded choice')]

    runner._raise_adapter_alarms(Adapter())
    runner._raise_adapter_alarms(object())  # an adapter without the method
    assert raised == [('name:stage', '2051')]


# --- the council: cache, assessment, the record ----------------------------------------------------------------------


def _council(tmp_path, pins=None):
    stage = dict(STAGE, site_measurements=pins or {})
    meta = {'aggregation_statistic': 'mean'}
    return types.SimpleNamespace(
        BASE_URL='http://hilltop.example/', HTS='data.hts', UTC_OFFSET='+12:00', CACHE_DIR=tmp_path,
        SERIES={'stage': stage}, usable=lambda _s, _r: True,
        DATASETS={'stage-1h': {'series': 'stage', 'metadata': dict(meta, frequency_interval='1h')},
                  'stage-10min': {'series': 'stage', 'metadata': dict(meta, frequency_interval='10min')}},
    )  # fmt: skip


def _fill_cache(wcrc, config):
    """Every name listing each site cached, as the cache command does: live names 2026-01-01..31 at 5 min, bubbler 1
    at Arnold (dead) a month in 2024."""
    live = np.arange(np.datetime64('2026-01-01T12:00', 's'), np.datetime64('2026-01-31T12:00', 's'),
                     np.timedelta64(5, 'm'))  # fmt: skip
    dead = np.arange(np.datetime64('2024-10-01T12:00', 's'), np.datetime64('2024-10-29T11:45', 's'),
                     np.timedelta64(5, 'm'))  # fmt: skip
    for (s, m), to in TO.items():
        t = dead if to != LIVE_TO else live
        wcrc.series[(SITES[s], m)] = (t, np.full(t.size, 1200.0), None)
    adapter = hilltop_council.make_adapter(config)
    jobs = list(hilltop_council.cache_jobs(config, adapter, save=True))
    for _key, _s, sid, row, m in jobs:
        hilltop.cache_record(adapter.source, sid, row, m, config.CACHE_DIR, start=np.datetime64('2024-01-01'),
                             end=np.datetime64('2026-02-01'), now='2026-02-01T00:00')  # fmt: skip
    return jobs


def test_the_cache_holds_every_name_listing_a_site(wcrc, tmp_path):
    jobs = _fill_cache(wcrc, _council(tmp_path))
    assert sorted((j[2], j[4]['MeasurementName']) for j in jobs) == sorted(TO)


def test_the_cache_takes_a_unit_with_the_same_factor(wcrc, tmp_path):
    # WCRC's Karamea encoder serves m3/s where config says m3/sec (review wcrc-names-plan-1, finding 4): 0.12's cache
    # compared the strings and skipped it, leaving no cache, no backfill and no assessment for the site
    config = _council(tmp_path)
    config.SERIES = {'flow': {'measurement': ['Flow (bubbler 1)', 'Flow (encoder)'], 'variable': 'streamflow',
                              'statistic': 'mean', 'units': 'm3/sec'}}  # fmt: skip
    wcrc.sitelists = {'Flow (bubbler 1)': _sitelist(('137',)), 'Flow (encoder)': _sitelist(('137',))}
    wcrc.measurement_lists = {SITES['137']: _mlist('137', 'm3/s').replace(B1, 'Flow (bubbler 1)').replace(
        RAD, 'Flow (encoder)')}  # fmt: skip
    jobs = list(hilltop_council.cache_jobs(config, hilltop_council.make_adapter(config)))
    assert sorted(j[4]['MeasurementName'] for j in jobs) == ['Flow (bubbler 1)', 'Flow (encoder)']


def test_the_assessment_judges_each_site_on_its_resolved_name_and_stations_records_it(wcrc, tmp_path):
    config = _council(tmp_path, pins={'137': RAD})
    _fill_cache(wcrc, config)
    a = hilltop_council.assess(config, as_of='2026-02-01T00:00', candidates=('10min',))
    assert {s: r['name'] for s, r in a['resolved']['stage'].items()} == {'137': RAD, '703': RAD, '2051': RAD}
    for sid in SITES:  # one measurement each: the chosen one
        assert list(a['sites'][sid]['measurements']) == [RAD]
    assert sorted(a['summary']['stage']['10min']['kept']) == ['137', '2051', '703']  # no 'no cached record'
    text = hilltop_council.stations_text(config, a)
    ns = {}
    exec(text, ns)  # noqa: S102 - the generated module
    assert ns['MEASUREMENTS']['stage']['703'] == {'name': RAD, 'listed': NAMES}
    assert ns['MEASUREMENTS']['stage']['137'] == {'name': RAD, 'listed': [B1, RAD]}
    assert sorted(ns['STAGE_10MIN']) == ['137', '2051', '703']
    adapter = _adapter(series=config.SERIES, record=ns['MEASUREMENTS'])
    assert sorted(adapter.stations('stage')) == ['137', '2051', '703'] and adapter.drain_alarms() == []


def test_an_assessment_long_after_the_pull_resolves_as_one_right_after_it(wcrc, tmp_path):
    # activity is judged among a site's own names, not against the assessment's time: an `assess` six weeks after the
    # pull (or after `cache --sites` refreshed only another site) must not send Arnold back to its dead bubbler 1
    # (review wcrc-names-code-1, finding 6)
    config = _council(tmp_path)
    _fill_cache(wcrc, config)
    for as_of in ('2026-02-01T00:00', '2026-03-15T00:00'):
        resolved = hilltop_council.assess(config, as_of=as_of, candidates=('10min',))['resolved']['stage']
        assert {s: r['name'] for s, r in resolved.items()} == {'137': B1, '703': RAD, '2051': RAD}, as_of


def test_verify_matches_measurement_names_whole():
    # 'Stage' is a substring of 'Stage (radar)': a site left out for its radar must not be read as left out for Stage
    a = {'summary': {'g': {'10min': {'kept': [], 'left_out': [{'site_id': '1', 'reasons': [
        'does not fit: Stage (radar)']}]}}}, 'sites': {}}  # fmt: skip
    assert hilltop_council.verify(a, {'k': 'Stage'}, {'T': 'k'}, {'k': 'g'}, '10min', {'T': {'1': {}}}) == []
    assert hilltop_council.verify(a, {'k': [RAD]}, {'T': 'k'}, {'k': 'g'}, '10min', {'T': {'1': {}}}) != []


def test_a_one_name_council_assessment_is_unchanged(wcrc, tmp_path):
    config = _council(tmp_path)
    config.SERIES = {'stage': dict(STAGE, measurement=RAD)}
    _fill_cache(wcrc, config)
    a = hilltop_council.assess(config, as_of='2026-02-01T00:00', candidates=('10min',))
    assert 'resolved' not in a and 'chosen' not in a
    assert 'MEASUREMENTS' not in hilltop_council.stations_text(config, a)
    assert hilltop_assess.assess(tmp_path, SERVER, {'stage': ((RAD,), 'mean')}, candidates=('10min',),
                                 as_of='2026-02-01T00:00')['sites'].keys() == a['sites'].keys()  # fmt: skip
