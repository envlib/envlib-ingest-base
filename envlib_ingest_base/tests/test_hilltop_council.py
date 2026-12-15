"""hilltop_council and hilltop.site_rule: council boilerplate in the toolkit (plan mdc-gaps-plan-1, step 5).

The fixtures in data/councils/ come from the councils' own configs and from the 2026-12-08 gate build, not through
these helpers (planning/mdc/make_council_fixtures.py). The dataset ids are hashed from the identity fields, so the
helper must reproduce every key exactly: a difference would change a live dataset.
"""

import gzip
import json
import pathlib
import textwrap
import types

import numpy as np
import pytest
from envlib import Metadata

from envlib_ingest_base import hilltop, hilltop_council

DATA = pathlib.Path(__file__).parent / 'data' / 'councils'
TABLES = types.SimpleNamespace(FLOW_10MIN='FLOW_10MIN', STAGE_10MIN='STAGE_10MIN', RAIN_10MIN='RAIN_10MIN')
MDC_STAGE = {'gage_height': {'precision': 3, 'min_value': -5.0, 'max_value': 100.0}}


def _gdc():
    return hilltop_council.datasets(owner='gdc', abbrev='GDC', council='Gisborne District Council', region='Tairawhiti',
                                    attribution='Data licenced by Gisborne District Council (CC-BY-4.0).',
                                    interval='10min', subhourly=('streamflow', 'gage_height', 'precipitation'),
                                    stations=TABLES)  # fmt: skip


def _mdc():
    return hilltop_council.datasets(owner='mdc', abbrev='MDC', council='Marlborough District Council',
                                    region='Marlborough',
                                    attribution='Data licenced by Marlborough District Council (CC-BY-4.0).',
                                    interval='10min', subhourly=('streamflow', 'gage_height'), stations=TABLES,
                                    encodings=MDC_STAGE)  # fmt: skip


@pytest.mark.parametrize(('make', 'fixture'), [(_gdc, 'gdc_datasets.json'), (_mdc, 'mdc_datasets.json')])
def test_the_helper_reproduces_each_councils_datasets_key_for_key(make, fixture):
    want = json.loads((DATA / fixture).read_text())
    got = json.loads(json.dumps(make()))  # as JSON, as the fixture is
    assert list(got) == list(want)
    for name in want:
        assert got[name] == want[name], name


GDC_IDS = {'streamflow': '1f1aca27dde704a4097ceb6b', 'gage_height': '0190bc1591bdb03ed7e8de1a',
           'precipitation': '6aaac3fae3a94f130ded39a8', 'streamflow_10min': 'd7e8b82b701b2272842152d0',
           'gage_height_10min': '32f28b86b6499fd5898a13b1', 'precipitation_10min': '0e52786e1a693dc21d01de2c'}
# MDC: the held config's four, and the rain id of the 2026-12-08 gate build
MDC_IDS = {'streamflow': 'ce1977f545c85f9cf265b8d3', 'gage_height': '34d5f192ff4a68f529bd7d1e',
           'precipitation': '9192ccd934b59506cd905bfb', 'streamflow_10min': 'f15338f6eba4ad0f528b3b26',
           'gage_height_10min': 'b3665d9c83c79adc23006741'}  # fmt: skip


@pytest.mark.parametrize(('make', 'ids'), [(_gdc, GDC_IDS), (_mdc, MDC_IDS)])
def test_the_dataset_ids_are_pinned(make, ids):
    # GDC's six equal the six live catalogue entries (checked 2026-12-08)
    got = {n: Metadata(**c['metadata']).to_dict()['envlib_dataset_version_id'] for n, c in make().items()}
    assert got == ids


def test_encodings_and_site_rule_refuse_input_mistakes():
    base = {'owner': 'mdc', 'abbrev': 'MDC', 'council': 'M', 'region': 'M', 'attribution': 'a'}
    with pytest.raises(ValueError, match="encodings key 'stage'"):  # the series key, not the variable
        hilltop_council.datasets(**base, encodings={'stage': MDC_STAGE['gage_height']})
    with pytest.raises(ValueError, match='exactly precision, min_value and max_value'):
        hilltop_council.datasets(**base, encodings={'gage_height': {'max_value': 100.0}})
    with pytest.raises(TypeError, match="string '12881'"):
        hilltop.site_rule(excluded=('12881'))  # the slip under test: no comma
    assert not hilltop.site_rule(excluded=('12881',))('12881', {})


def test_a_table_not_written_yet_is_empty_and_a_subhourly_dataset_needs_an_interval():
    d = hilltop_council.datasets(owner='x', abbrev='X', council='X', region='X', attribution='X', interval='10min',
                                 subhourly=('streamflow',), stations=types.SimpleNamespace(SLOTS={}))  # fmt: skip
    assert d['streamflow_10min']['stations'] == {}
    with pytest.raises(ValueError, match='needs an interval'):
        hilltop_council.datasets(owner='x', abbrev='X', council='X', region='X', attribution='X',
                                 subhourly=('streamflow',))  # fmt: skip


@pytest.mark.parametrize('council', ['gdc', 'mdc'])
def test_the_site_rule_reproduces_each_councils_usable_sites(council):
    case = json.loads((DATA / 'site_rules.json').read_text())[council]
    rule = hilltop.site_rule(**case['kwargs'])
    for meas, rows in case['rows'].items():
        assert sorted(sid for sid, r in rows.items() if rule(sid, r)) == case['usable'][meas], meas


def test_the_site_rule_criteria():
    rule = hilltop.site_rule(licences=('CC BY 4.0',), unlicensed=('7',), excluded=('8',), site_types=('GW',),
                             name_patterns=(r'\bWell\b',))  # fmt: skip
    assert rule('1', {'DataLicense': 'CC BY 4.0'}) and not rule('2', {})
    assert rule('7', {}) and not rule('7', {'DataLicense': 'Other'})  # allowlisted only without a licence
    assert not rule('8', {'DataLicense': 'CC BY 4.0'})
    assert not rule('1', {'DataLicense': 'CC BY 4.0', 'SiteType': 'GW'})
    assert not rule('1', {'DataLicense': 'CC BY 4.0', 'SiteName': 'Lagoon Well'})
    by_auth = hilltop.site_rule(authorities=('MDC',), unattributed=('5',))
    assert by_auth('1', {'RecordingAuthority1': 'MDC'}) and not by_auth('1', {'RecordingAuthority1': 'MDC-WM'})
    assert by_auth('5', {'RecordingAuthority1': None}) and not by_auth('6', {'RecordingAuthority1': ''})
    assert by_auth('5', {'RecordingAuthority1': ''})  # an empty element is no authority
    assert not by_auth('5', {'RecordingAuthority1': 'MDC-WM'})  # allowlisted only while it has no authority


def _gdc_tables():
    a = json.loads(gzip.decompress((DATA / 'gdc_assessment.json.gz').read_bytes()))
    series = {'flow': 'Flow', 'stage': 'Water Level', 'rain': 'Rainfall'}
    sub = {'FLOW_10MIN': 'flow', 'STAGE_10MIN': 'stage', 'RAIN_10MIN': 'rain'}
    return a, series, sub


def test_stations_rebuilds_gdcs_file_byte_for_byte():
    a, series, sub = _gdc_tables()
    slots, subs = hilltop_council.tables(a, series, sub, '10min', '2026-10-02T00:00', per_station=False)
    groups = {'flow': 'flow_stage', 'stage': 'flow_stage', 'rain': 'rain'}
    assert hilltop_council.verify(a, series, sub, groups, '10min', subs) == []
    text = (DATA / 'gdc_stations.py.txt').read_text()
    header = text.split('"""')[1]
    assert hilltop_council.render(slots, subs, header) == text
    assert [len(subs[t]) for t in sub] == [29, 33, 57]


def test_each_station_starts_at_the_later_of_the_history_start_and_its_own():
    # per station (code review mdc-gaps-code-1, finding 5): on GDC's committed assessment only 3160's stage moves,
    # to its proposed 2026-11-01 (its cache begins 2026-11-10)
    a, series, sub = _gdc_tables()
    _s, one = hilltop_council.tables(a, series, sub, '10min', '2026-10-02T00:00', per_station=False)
    _s, own = hilltop_council.tables(a, series, sub, '10min', '2026-10-02T00:00')
    moved = {(t, sid): (one[t][sid]['start'], v['start']) for t in sub for sid, v in own[t].items()
             if v['start'] != one[t][sid]['start']}  # fmt: skip
    assert moved == {('STAGE_10MIN', '3160'): ('2026-10-02T00:00', '2026-11-01T00:00')}
    assert {t: set(d) for t, d in own.items()} == {t: set(d) for t, d in one.items()}


def test_verify_finds_a_table_that_disagrees_with_the_summary():
    a, series, sub = _gdc_tables()
    slots, subs = hilltop_council.tables(a, series, sub, '10min', '2026-10-02T00:00')
    groups = {'flow': 'flow_stage', 'stage': 'flow_stage', 'rain': 'rain'}
    dropped = dict(subs, FLOW_10MIN=dict(list(subs['FLOW_10MIN'].items())[1:]))
    assert any('kept by the assessment but missing' in p for p in hilltop_council.verify(a, series, sub, groups,
                                                                                         '10min', dropped))  # fmt: skip
    assert slots['flow']  # every usable flow series has a slot


def _write_record(cache, server, meas, sid, first):
    d = hilltop.site_dir(cache, server, meas, sid)
    d.mkdir(parents=True)
    t = (np.datetime64(first, 'us') + np.arange(3) * np.timedelta64(5, 'm')).astype('int64')
    np.savez(d / 'p.npz', t=t, v=np.ones(3), q=np.full(3, np.nan))
    (d / 'manifest.json').write_text(json.dumps({'pieces': [{'file': 'p.npz', 'start': '', 'end': '', 'n': 3}]}))


def test_history_start_is_the_first_whole_day_of_the_cache(tmp_path):
    _write_record(tmp_path, 'srv', 'Flow', '1', '2026-10-08T20:54')
    _write_record(tmp_path, 'srv', 'Rainfall', '2', '2026-10-09T03:00')
    assert hilltop_council.history_start(tmp_path, 'srv', ['Flow', 'Rainfall']) == '2026-10-09T00:00'
    _write_record(tmp_path, 'srv', 'Stage', '3', '2026-10-05T00:00')
    assert hilltop_council.history_start(tmp_path, 'srv', ['Flow', 'Stage']) == '2026-10-05T00:00'  # midnight stays
    assert hilltop_council.history_start(tmp_path, 'srv', ['Nothing']) is None


CONFIG = '''
import stations
from envlib_ingest_base import hilltop, hilltop_council

BASE_URL, HTS, UTC_OFFSET = 'http://hilltop.example/', 'data.hts', '+12:00'
usable = hilltop.site_rule(authorities=('X',))
SERIES = {
    'flow': {'measurement': 'Flow', 'variable': 'streamflow', 'statistic': 'point', 'units': 'cumecs'},
    'stage': {'measurement': 'Stage', 'variable': 'gage_height', 'statistic': 'point', 'units': 'm'},
    'rain': {'measurement': 'Rainfall', 'variable': 'precipitation', 'statistic': 'sum', 'units': 'mm',
             'logging': 'events', 'max_gap': '2h'},
}
CACHE_DIR = '@CACHE@'
DATASETS = hilltop_council.datasets(owner='x', abbrev='X', council='X Council', region='X', attribution='X',
                                    interval='10min', subhourly=('streamflow', 'gage_height'), stations=stations)
SLOTS = stations.SLOTS
LEAD_HOURS = 2
'''


def test_a_new_council_bootstraps_and_its_stations_take_no_event_slots(tmp_path):
    (tmp_path / 'config.py').write_text(CONFIG.replace('@CACHE@', str(tmp_path / 'cache')))
    config = hilltop_council.load_config(tmp_path / 'config.py')
    assert (tmp_path / 'stations.py').exists()  # written empty, so config could import it
    assert config.DATASETS['streamflow_10min']['stations'] == {} and config.SLOTS == {}
    assert hilltop_council.assessment_groups(config) == {'flow_stage': (('Flow', 'Stage'), 'mean'),
                                                         'rain': (('Rainfall',), 'sum')}  # fmt: skip
    assert hilltop_council.subhourly_plan(config) == ('10min', {'FLOW_10MIN': 'flow', 'STAGE_10MIN': 'stage'})
    _write_record(tmp_path / 'cache', 'hilltop.example_data.hts', 'Flow', '1', '2026-10-08T20:54')
    rec = {'slot_s': None, 'current_interval_s': 300.0, 'last': '2026-12-07T00:00:00', 'group': 'flow_stage',
           'candidates': {'10min': {'start': '2026-10-01'}}}
    rain = {'slot_s': 60, 'current_interval_s': 3600.0, 'last': '2026-12-07T00:00:00', 'group': 'rain',
            'candidates': {'10min': {'start': None}}}
    old = dict(rec, last='2026-10-20T00:00:00')  # fits, but silent for more than ACTIVE_DAYS before the assessment
    late = dict(rec, candidates={'10min': {'start': '2026-11-01'}})  # fits only from November
    a = {'as_of': '2026-12-08T00:00:00', 'sites': {
         '1': {'usable': True, 'name': 'One', 'measurements': {'Flow': rec, 'Stage': late, 'Rainfall': rain}},
         '2': {'usable': True, 'name': 'Two', 'measurements': {'Flow': old}}},
         'summary': {'flow_stage': {'10min': {'kept': ['1'], 'left_out': [{'site_id': '2', 'reasons': ['inactive']}]}},
                     'rain': {'10min': {'kept': [], 'left_out': []}}}}  # fmt: skip
    text = hilltop_council.stations_text(config, a)
    ns = {}
    exec(compile(text, 'stations.py', 'exec'), ns)  # noqa: S102 - the generated file, run as config would import it
    assert ns['HISTORY_START'] == '2026-10-09T00:00'
    assert set(ns['SLOTS']) == {'flow', 'stage'}  # the event series takes none
    assert ns['FLOW_10MIN'] == {'1': {'name': 'One', 'start': '2026-10-09T00:00'}}  # 2 is inactive
    assert ns['STAGE_10MIN'] == {'1': {'name': 'One', 'start': '2026-11-01T00:00'}}  # its own, later start
    assert ns['SLOTS']['flow'] == {'1': 300, '2': 300}  # but it keeps a slot
    (tmp_path / 'stations.py').write_text(text)
    again = hilltop_council.load_config(tmp_path / 'config.py')
    assert again.DATASETS['streamflow_10min']['stations'] == ns['FLOW_10MIN']
    # an older stations.py (MDC's *_SUBHOURLY tables, rain SLOTS) is refused at import, with the remedy, and the
    # command regenerates it from a bootstrap (code review mdc-gaps-code-1, finding 3)
    (tmp_path / 'stations.py').write_text("SLOTS = {'rain': {'1': 60}}\nFLOW_SUBHOURLY = {}\nSTAGE_SUBHOURLY = {}\n")
    with pytest.raises(ValueError, match=r"tables \['FLOW_SUBHOURLY', 'STAGE_SUBHOURLY'\].*regenerate it"):
        hilltop_council.load_config(tmp_path / 'config.py')
    # a council switching rain to events keeps its table names but holds old rain SLOTS: the command replaces them
    # rather than refusing them (code review mdc-gaps-code-1, finding 3, Sonnet)
    (tmp_path / 'stations.py').write_text("SLOTS = {'rain': {'1': 60}}\nFLOW_10MIN = {}\nSTAGE_10MIN = {}\n")
    switched = hilltop_council.load_config(tmp_path / 'config.py')
    sw = {}
    exec(compile(hilltop_council.stations_text(switched, a), 'stations.py', 'exec'), sw)  # noqa: S102
    assert 'rain' not in sw['SLOTS']
    (tmp_path / 'stations.py').unlink()
    boot = hilltop_council.load_config(tmp_path / 'config.py')
    regen = {}
    exec(compile(hilltop_council.stations_text(boot, a), 'stations.py', 'exec'), regen)  # noqa: S102
    assert set(regen['SLOTS']) == {'flow', 'stage'}  # the event series' old SLOTS are gone, not refused
    # without the raw cache, `stations` refuses rather than write unusable starts (finding 4)
    (tmp_path / 'config.py').write_text(CONFIG.replace('@CACHE@', str(tmp_path / 'no-cache')))
    nocache = hilltop_council.load_config(tmp_path / 'config.py')
    with pytest.raises(ValueError, match='no raw cache'):
        hilltop_council.stations_text(nocache, a)


def test_the_assess_command_passes_the_site_rule_the_factors_and_the_groups(monkeypatch, tmp_path):
    (tmp_path / 'config.py').write_text(CONFIG.replace('@CACHE@', str(tmp_path / 'cache')).replace(
        "'units': 'cumecs'}", "'units': 'cumecs', 'site_factors': {'9': 0.001}}"))  # fmt: skip
    config = hilltop_council.load_config(tmp_path / 'config.py')
    seen = {}
    monkeypatch.setattr(hilltop_council.hilltop_assess, 'assess', lambda *a, **kw: seen.update(args=a, **kw) or {})
    hilltop_council.assess(config, as_of='2026-12-08')
    assert seen['usable'] is config.usable
    assert seen['factors'] == {'Flow': {'9': 0.001}}
    assert seen['args'][1] == 'hilltop.example_data.hts'
    assert seen['args'][2] == hilltop_council.assessment_groups(config)


def test_stations_refuses_tables_that_disagree_with_the_assessment(tmp_path):
    (tmp_path / 'config.py').write_text(CONFIG.replace('@CACHE@', str(tmp_path / 'cache')))
    config = hilltop_council.load_config(tmp_path / 'config.py')
    _write_record(tmp_path / 'cache', 'hilltop.example_data.hts', 'Flow', '1', '2026-10-08T20:54')
    rec = {'slot_s': None, 'current_interval_s': 300.0, 'last': '2026-10-01T00:00:00', 'group': 'flow_stage',
           'candidates': {'10min': {'start': '2026-10-01'}}}  # inactive, so not in a table
    a = {'as_of': '2026-12-08T00:00:00', 'sites': {'1': {'usable': True, 'name': 'One', 'measurements': {
         'Flow': rec}}}, 'summary': {'flow_stage': {'10min': {'kept': ['1'], 'left_out': []}},
                                     'rain': {'10min': {'kept': [], 'left_out': []}}}}  # fmt: skip
    with pytest.raises(ValueError, match='kept by the assessment but missing'):
        hilltop_council.stations_text(config, a)


def test_assessment_groups_refuse_a_series_with_two_statistics():
    cfg = types.SimpleNamespace(SERIES={'flow': {'measurement': 'Flow'}},
                                DATASETS={'a': {'series': 'flow', 'metadata': {'aggregation_statistic': 'mean'}},
                                          'b': {'series': 'flow', 'metadata': {'aggregation_statistic': 'point'}}})
    with pytest.raises(ValueError, match="statistics 'mean' and 'point'"):
        hilltop_council.assessment_groups(cfg)


def test_the_cache_command_chooses_sites_through_the_adapter(monkeypatch, tmp_path):
    calls = []

    class Src:
        server = 's'

        def measurement_list(self, name):
            calls.append(name)

        def measurement(self, _name, meas, **_kw):
            return {'MeasurementName': meas, 'Units': 'cumecs'}

    class Adapter:
        source = Src()

        def __init__(self):
            self._listed = {}

        def discover(self, key):
            rows = {'2': {'SiteName': 'Two'}, '10': {'SiteName': 'Ten'}}
            self._listed[key] = {'Flow': rows | {'3': {'SiteName': 'Third party'}}}
            return rows, {sid: ['Flow'] for sid in rows}

    config = types.SimpleNamespace(SERIES={'flow': {'measurement': 'Flow', 'variable': 'streamflow',
                                                    'statistic': 'point', 'units': 'cumecs'}}, CACHE_DIR=tmp_path)
    saved = []
    monkeypatch.setattr(hilltop, 'save_sites', lambda rows, *_a, **_k: saved.append(sorted(rows)))
    got = [j[2] for j in hilltop_council.cache_jobs(config, Adapter(), save=True)]
    assert got == ['2', '10']  # the adapter's usable sites, in SiteID order
    assert saved == [['10', '2', '3']]  # the whole SiteList is saved for the assessment


def _cache_setup(fail):
    """A cache_jobs adapter over sites 1..4 whose MeasurementList request raises for the SiteNames in ``fail``."""

    class Src:
        server, max_consecutive_failures = 's', 2

        def measurement_list(self, name):
            if name in fail:
                msg = 'No results returned from URL request'
                raise ValueError(msg)

        def measurement(self, _name, meas, **_kw):
            return {'MeasurementName': meas, 'Units': 'cumecs'}

    class Adapter:
        source = Src()

        def __init__(self):
            self._listed = {}

        def discover(self, key):
            rows = {str(i): {'SiteName': f'S{i}'} for i in range(1, 5)}
            self._listed[key] = {'Flow': rows}
            return rows, {sid: ['Flow'] for sid in rows}

    config = types.SimpleNamespace(SERIES={'flow': {'measurement': 'Flow', 'variable': 'streamflow',
                                                    'statistic': 'point', 'units': 'cumecs'}})  # fmt: skip
    return config, Adapter()


def test_the_cache_command_goes_on_past_a_failed_measurement_list(caplog):
    # 0.12.0 stopped the whole pull on one empty answer (review gwrc-plan-1, finding 5)
    config, adapter = _cache_setup({'S2'})
    assert [j[2] for j in hilltop_council.cache_jobs(config, adapter)] == ['1', '3', '4']
    assert 'flow 2: the MeasurementList request failed; skipped: No results returned' in caplog.text
    assert 'skipped after a failed MeasurementList request: flow 2 ' in caplog.text  # named again at the end
    config, adapter = _cache_setup({'S2', 'S4'})  # a success between two failures resets the run of failures
    assert [j[2] for j in hilltop_council.cache_jobs(config, adapter)] == ['1', '3']


def test_the_cache_command_stops_on_a_run_of_failures():
    config, adapter = _cache_setup({'S2', 'S3'})
    with pytest.raises(ValueError, match='No results returned'):
        list(hilltop_council.cache_jobs(config, adapter))


def _estimate_setup(fetch_fails=()):
    """cache_estimate over sites 1..4: site 1 ended in 1991 (outside any window), the others are live; a fetch at a
    SiteName in ``fetch_fails`` raises as GWRC's dead sites did (2026-12-09)."""
    fetched = []

    class Src:
        server, max_consecutive_failures, _offset = 's', 2, np.timedelta64(12, 'h')

        def measurement_list(self, name):
            pass

        def measurement(self, name, meas, **_kw):
            to = '1991-12-22 05:15:00' if name == 'S1' else '2026-12-09 10:00:00'
            return {'MeasurementName': meas, 'Units': 'cumecs', 'From': '1980-01-01 00:00:00', 'To': to}

        def fetch(self, name, _m, a, b):
            fetched.append(name)
            if name in fetch_fails:
                msg = f'{name!r}: No rating in the file'
                raise hilltop.FetchError(msg)
            t = np.arange(a, b, np.timedelta64(5, 'm'))
            return t, np.ones(t.size), np.zeros(t.size), 0

    class Adapter:
        source = Src()

        def __init__(self):
            self._listed = {}

        def discover(self, key):
            rows = {str(i): {'SiteName': f'S{i}'} for i in range(1, 5)}
            self._listed[key] = {'Flow': rows}
            return rows, {sid: ['Flow'] for sid in rows}

    config = types.SimpleNamespace(SERIES={'flow': {'measurement': 'Flow', 'variable': 'streamflow',
                                                    'statistic': 'point', 'units': 'cumecs'}})  # fmt: skip
    traffic =types.SimpleNamespace(requests=0, bytes=0)
    return config, Adapter(), traffic, fetched


NOW = np.datetime64('2026-12-09T00:00', 'us')


def test_the_estimate_takes_no_sample_of_a_series_outside_the_window(capsys):
    # 0.12.1 sampled a day at the end of every series, even one that ended decades before the window, and GWRC's dead
    # sites answer such a sample with errors ('No rating in the file ...')
    config, adapter, traffic, fetched = _estimate_setup()
    rows = hilltop_council.cache_estimate(config, adapter, traffic, None, 60, NOW)
    assert 'S1' not in fetched and sorted(fetched) == ['S2', 'S3', 'S4']
    assert [r[1] for r in rows] == ['1', '2', '3', '4'] and rows[0][3:] == (0.0, 0, 0, 0)  # still listed, 0 days
    assert '4 series' in capsys.readouterr().out


def test_the_estimate_goes_on_past_a_failed_sample(caplog):
    config, adapter, traffic, _f = _estimate_setup(fetch_fails={'S3'})
    rows = hilltop_council.cache_estimate(config, adapter, traffic, None, 60, NOW)
    assert [r[1] for r in rows] == ['1', '2', '4']
    assert 'flow 3: the sample request failed; skipped' in caplog.text
    config, adapter, traffic, _f = _estimate_setup(fetch_fails={'S2', 'S4'})  # a success between resets the run
    assert [r[1] for r in hilltop_council.cache_estimate(config, adapter, traffic, None, 60, NOW)] == ['1', '3']
    config, adapter, traffic, _f = _estimate_setup(fetch_fails={'S3', 'S4'})
    with pytest.raises(hilltop.FetchError):  # a run of failures: the server is down
        hilltop_council.cache_estimate(config, adapter, traffic, None, 60, NOW)


def test_the_assess_command_passes_each_series_exclusions(monkeypatch, tmp_path):
    (tmp_path / 'config.py').write_text(CONFIG.replace('@CACHE@', str(tmp_path / 'cache')).replace(
        "'units': 'm'}", "'units': 'm', 'excluded': ('7', '8')}"))  # fmt: skip
    config = hilltop_council.load_config(tmp_path / 'config.py')
    seen = {}
    monkeypatch.setattr(hilltop_council.hilltop_assess, 'assess', lambda *a, **kw: seen.update(args=a, **kw) or {})
    hilltop_council.assess(config, as_of='2026-12-08')
    assert seen['excluded'] == {'Stage': frozenset({'7', '8'})}


def test_the_module_docstring_names_every_command():
    doc = textwrap.dedent(hilltop_council.__doc__)
    for c in ('cache', 'assess', 'stations'):
        assert f'``{c}' in doc
