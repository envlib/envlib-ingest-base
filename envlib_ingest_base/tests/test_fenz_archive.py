"""fenz.FenzArchiveAdapter: FENZ's 2021 archive (one CliDB product per JSON file), against files built the way the
archive is built (``{'PerformanceLog', 'Products': [{..., 'data': [{'tupleTime', 'value', 'dataFlags', 'QAFlags',
...}]}]}``, UTC stamps ending ``+00:00``, the ordinary flag 68 with null ``QAFlags``). Plus the rain cases of plan
review fenz-archive-plan-1: the archive's hourly and 30-min eras through ``runner.dataset_values`` with and without a
10-min slot."""

import json
import types

import numpy as np
import pytest

from envlib_ingest_base import fenz, runner

SERIES = {
    'temp': {'type': 'air_temperature', 'unit': '°C', 'offset': 273.15},
    'rain': {'type': 'precipitation_amount', 'unit': 'mm'},
    'wind': {'type': 'wind_speed', 'unit': 'kph', 'factor': 1 / 3.6, 'archive_factor': 1.0},
    'gust': {'type': 'wind_speed', 'unit': 'kph', 'factor': 1 / 3.6},  # no archive_factor: the API's factor applies
    'rh': {'type': 'relative_humidity', 'unit': '%', 'factor': 0.01},
    'dir': {'type': 'wind_from_direction', 'unit': '°'},
}
FILES = {
    'temp': ('CLIDB air_temperature', 'CliDB air_temperature'),
    'rain': ('CLiDB precipitation_amout', 'CliDB precipitation_amount'),  # the archive's own spelling of the folder
    'wind': ('CLiDB wind_speed', 'CliDB wind_speed'),
    'gust': ('CLiDB wind_speed', 'CliDB wind_speed'),
    'rh': ('CliDB relative_humidity', 'CliDB relative_humidity'),
    'dir': ('CliDB wind_from_direction', 'CliDB wind_from_direction'),
}
STATIONS = {'a_hv': {'lon': 172.1, 'lat': -43.1, 'name': 'A'}}
RETIRED = {'old_hv': {'lon': 172.2, 'lat': -43.2, 'name': 'Old'}}
IDS = {'a_hv': 'CLIDB_1', 'old_hv': '43.20000S 172.20000E V1.0'}


def _row(stamp, value, df=68, qa=None):
    return {'_value_1': None, 'QAFlags': qa, 'dataFlags': df, 'minusError': None, 'plusError': None,
            'productID': None, 'tupleTime': f'{stamp}+00:00', 'value': value}  # fmt: skip


def _write(root, key, clidb, rows, *, products=1):
    folder, meas = FILES[key]
    d = root / folder
    d.mkdir(parents=True, exist_ok=True)
    prod = {'performanceLog': None, 'data': rows, 'isDisabled': False, 'disabledEndDate': None,
            'disabledStartDate': None, 'endDate': '2021-05-05T12:00:00+00:00',
            'externalProductID': f'{meas}: {clidb}', 'productID': 1, 'startDate': '1970-01-01T00:00:00+00:00',
            'status': 'OK'}  # fmt: skip
    (d / f'{meas}+{clidb}.json').write_text(json.dumps({'PerformanceLog': None, 'Products': [prod] * products}))


def _ten_min(start, n, value=1.0):
    t0 = np.datetime64(start, 'm')
    return [_row(str(t0 + np.timedelta64(10 * i, 'm')) + ':00', value) for i in range(n)]


def _adapter(root, **kw):
    for key in FILES:
        (root / FILES[key][0]).mkdir(parents=True, exist_ok=True)
    args = {'ids': IDS, 'stations': STATIONS, 'retired': RETIRED, 'files': FILES} | kw
    return fenz.FenzArchiveAdapter(root, SERIES, **args)


def _stamps(t):
    return [str(x)[:16] for x in t]


# --- the flag rule ---------------------------------------------------------------------------------------------


def test_only_the_ordinary_flag_is_kept(tmp_path):
    rows = _ten_min('2010-01-01T03:00', 12, 5.0)
    rows[3] = _row('2010-01-01T03:30:00', 9.0, df=73, qa=5)  # a noon-observation flag away from noon
    rows[5] = _row('2010-01-01T03:50:00', 9.0, df=68, qa=2)  # suspect
    rows[7] = _row('2010-01-01T04:10:00', 9.0, df=68, qa=1)
    rows[9] = _row('2010-01-01T04:30:00', 9.0, df=None, qa=7)
    _write(tmp_path, 'temp', 'CLIDB_1', rows)
    t, v, q = _adapter(tmp_path).record('temp', 'a_hv')
    assert _stamps(t) == [r['tupleTime'][:16] for i, r in enumerate(rows) if i not in (3, 5, 7, 9)]
    assert np.allclose(v, 5.0 + 273.15)
    assert np.isnan(q).all()


def test_ok_every_reading_ordinary(tmp_path):
    rows = _ten_min('2010-01-01T03:00', 12, 5.0)
    _write(tmp_path, 'temp', 'CLIDB_1', rows)
    t, _v, _q = _adapter(tmp_path).record('temp', 'a_hv')
    assert t.size == 12


def test_a_noon_observation_sharing_the_logger_stamp_leaves_the_logger_reading(tmp_path):
    # the flag filter runs before deduplication: in the other order the two values conflict and both are dropped
    rows = _ten_min('2010-01-01T23:00', 13, 5.0)  # 23:00 .. 01:00, so 00:00 has neighbours
    rows.insert(6, _row('2010-01-02T00:00:00', 7.5, df=73, qa=5))
    _write(tmp_path, 'temp', 'CLIDB_1', rows)
    t, v, _q = _adapter(tmp_path).record('temp', 'a_hv')
    i = _stamps(t).index('2010-01-02T00:00')
    assert v[i] == pytest.approx(5.0 + 273.15)
    assert t.size == 13


def test_a_lone_noon_reading_is_judged_after_the_flag_filter(tmp_path):
    # 00:00 is lone only once the suspect readings around it are gone: the noon rule must run after the flag rule
    rows = [
        _row('2010-01-01T23:00:00', 4.0, qa=2),
        _row('2010-01-02T00:00:00', 6.0),
        _row('2010-01-02T01:00:00', 4.0, qa=2),
    ]
    rows += _ten_min('2010-01-02T06:00', 6, 3.0)
    _write(tmp_path, 'temp', 'CLIDB_1', rows)
    t, _v, _q = _adapter(tmp_path).record('temp', 'a_hv')
    assert '2010-01-02T00:00' not in _stamps(t)
    assert t.size == 6


def test_ok_lone_noon_rain_is_kept(tmp_path):
    # the noon rule is for NOON_RULE_TYPES only: a rain gauge's lone 00:00 reading is real
    rows = [
        _row('2010-01-01T23:00:00', 0.2, qa=2),
        _row('2010-01-02T00:00:00', 0.4),
        _row('2010-01-02T01:00:00', 0.2, qa=2),
    ]
    _write(tmp_path, 'rain', 'CLIDB_1', rows)
    t, v, _q = _adapter(tmp_path).record('rain', 'a_hv')
    assert _stamps(t) == ['2010-01-02T00:00']
    assert v.tolist() == [0.4]


def test_ok_noon_reading_with_a_logger_neighbour_is_kept(tmp_path):
    rows = [_row('2010-01-01T23:30:00', 4.0), _row('2010-01-02T00:00:00', 6.0)]
    _write(tmp_path, 'temp', 'CLIDB_1', rows)
    t, _v, _q = _adapter(tmp_path).record('temp', 'a_hv')
    assert _stamps(t) == ['2010-01-01T23:30', '2010-01-02T00:00']


# --- units, stamps and duplicates ------------------------------------------------------------------------------


def test_wind_speed_is_metres_per_second_in_the_archive(tmp_path):
    _write(tmp_path, 'wind', 'CLIDB_1', _ten_min('2010-01-01T03:00', 6, 3.6))
    _t, v, _q = _adapter(tmp_path).record('wind', 'a_hv')
    assert np.allclose(v, 3.6)


def test_ok_without_archive_factor_the_api_factor_applies(tmp_path):
    _write(tmp_path, 'gust', 'CLIDB_1', _ten_min('2010-01-01T03:00', 6, 3.6))
    _t, v, _q = _adapter(tmp_path).record('gust', 'a_hv')
    assert np.allclose(v, 1.0)


def test_stamps_snap_within_a_minute_and_farther_ones_are_dropped(tmp_path):
    rows = [_row('2010-01-01T03:00:00', 1.0), _row('2010-01-01T03:09:00', 1.0), _row('2010-01-01T03:15:00', 1.0),
            _row('2010-01-01T03:30:00', 1.0)]  # fmt: skip
    _write(tmp_path, 'temp', 'CLIDB_1', rows)
    t, _v, _q = _adapter(tmp_path).record('temp', 'a_hv')
    assert _stamps(t) == ['2010-01-01T03:00', '2010-01-01T03:10', '2010-01-01T03:30']


def test_conflicting_duplicates_are_dropped_and_equal_ones_collapse(tmp_path):
    rows = _ten_min('2010-01-01T03:00', 6, 1.0)
    rows.append(_row('2010-01-01T03:10:00', 2.0))  # conflicts with 03:10 = 1.0
    rows.append(_row('2010-01-01T03:20:00', 1.0))  # equals 03:20
    _write(tmp_path, 'rain', 'CLIDB_1', rows)
    t, _v, _q = _adapter(tmp_path).record('rain', 'a_hv')
    assert _stamps(t) == ['2010-01-01T03:00', '2010-01-01T03:20', '2010-01-01T03:30', '2010-01-01T03:40',
                          '2010-01-01T03:50']  # fmt: skip


def test_null_values_are_dropped(tmp_path):
    rows = _ten_min('2010-01-01T03:00', 3, 1.0)
    rows[1]['value'] = None
    _write(tmp_path, 'rain', 'CLIDB_1', rows)
    t, _v, _q = _adapter(tmp_path).record('rain', 'a_hv')
    assert t.size == 2


def test_the_window_is_applied_after_the_rules(tmp_path):
    # a 00:00 reading with a neighbour only outside the window is not lone: the noon rule sees the whole record
    rows = [_row('2010-01-01T23:30:00', 4.0), _row('2010-01-02T00:00:00', 6.0), _row('2010-01-02T03:00:00', 6.0)]
    _write(tmp_path, 'temp', 'CLIDB_1', rows)
    ad = _adapter(tmp_path)
    noon = np.datetime64('2010-01-02T00:00')
    t, _v, _q = ad.record('temp', 'a_hv', start=noon, end=noon)
    assert _stamps(t) == ['2010-01-02T00:00']


def test_a_retired_station_reads_its_own_file(tmp_path):
    _write(tmp_path, 'rain', IDS['old_hv'], _ten_min('2005-01-01T00:00', 3, 0.2))
    t, _v, _q = _adapter(tmp_path).record('rain', 'old_hv')
    assert t.size == 3


# --- missing data and refusals ---------------------------------------------------------------------------------


def test_a_missing_file_is_an_empty_record(tmp_path):
    t, v, q = _adapter(tmp_path).record('rain', 'a_hv')
    assert t.size == v.size == q.size == 0


def test_an_empty_product_is_an_empty_record(tmp_path):
    _write(tmp_path, 'rain', 'CLIDB_1', [])
    t, _v, _q = _adapter(tmp_path).record('rain', 'a_hv')
    assert t.size == 0


def test_a_ref_outside_ids_is_refused(tmp_path):
    with pytest.raises(KeyError, match='not in the archive ids'):
        _adapter(tmp_path).record('rain', 'b_hv')


def test_a_series_outside_files_is_refused(tmp_path):
    ad = _adapter(tmp_path, files={k: v for k, v in FILES.items() if k != 'rain'})
    with pytest.raises(KeyError, match='no archive file'):
        ad.record('rain', 'a_hv')


def test_a_missing_folder_is_refused_at_construction(tmp_path):
    with pytest.raises(ValueError, match='folder'):
        fenz.FenzArchiveAdapter(tmp_path, SERIES, ids=IDS, stations=STATIONS, retired=RETIRED, files=FILES)


def test_one_id_for_two_refs_is_refused(tmp_path):
    stations = {**STATIONS, 'b_hv': {'lon': 172.3, 'lat': -43.3, 'name': 'B'}}
    with pytest.raises(ValueError, match='more than one ref'):
        _adapter(tmp_path, stations=stations, ids={**IDS, 'b_hv': 'CLIDB_1'})


def test_a_flag_other_than_68_with_null_qaflags_is_dropped(tmp_path):
    # the dataFlags half of the rule: QAFlags null is not enough
    rows = _ten_min('2010-01-01T03:00', 6, 5.0)
    rows[2] = _row('2010-01-01T03:20:00', 9.0, df=70, qa=None)
    _write(tmp_path, 'temp', 'CLIDB_1', rows)
    t, _v, _q = _adapter(tmp_path).record('temp', 'a_hv')
    assert '2010-01-01T03:20' not in _stamps(t)
    assert t.size == 5


def test_qaflags_zero_is_not_ordinary(tmp_path):
    # only a null QAFlags is ordinary: 0 is a flag value like any other
    rows = _ten_min('2010-01-01T03:00', 6, 5.0)
    rows[2] = _row('2010-01-01T03:20:00', 9.0, df=68, qa=0)
    _write(tmp_path, 'temp', 'CLIDB_1', rows)
    t, _v, _q = _adapter(tmp_path).record('temp', 'a_hv')
    assert t.size == 5


@pytest.mark.parametrize('key', ['temp', 'rh', 'wind'])
def test_the_noon_rule_covers_each_noon_rule_type(tmp_path, key):
    # air temperature, RH and wind speed (fenz.NOON_RULE_TYPES); wind direction and rain are not judged
    rows = [_row('2010-01-02T00:00:00', 6.0), *_ten_min('2010-01-02T06:00', 3, 3.0)]
    _write(tmp_path, key, 'CLIDB_1', rows)
    t, _v, _q = _adapter(tmp_path).record(key, 'a_hv')
    assert '2010-01-02T00:00' not in _stamps(t)


def test_ok_the_noon_rule_skips_wind_direction(tmp_path):
    rows = [_row('2010-01-02T00:00:00', 270.0), *_ten_min('2010-01-02T06:00', 3, 90.0)]
    _write(tmp_path, 'dir', 'CLIDB_1', rows)
    t, _v, _q = _adapter(tmp_path).record('dir', 'a_hv')
    assert '2010-01-02T00:00' in _stamps(t)


def test_archive_offset_applies(tmp_path):
    series = {**SERIES, 'temp': {**SERIES['temp'], 'archive_offset': 0.0}}
    _write(tmp_path, 'temp', 'CLIDB_1', _ten_min('2010-01-01T03:00', 3, 5.0))
    for key in FILES:
        (tmp_path / FILES[key][0]).mkdir(parents=True, exist_ok=True)
    ad = fenz.FenzArchiveAdapter(tmp_path, series, ids=IDS, stations=STATIONS, retired=RETIRED, files=FILES)
    _t, v, _q = ad.record('temp', 'a_hv')
    assert np.allclose(v, 5.0)


def test_a_file_with_no_products_is_refused(tmp_path):
    folder, meas = FILES['rain']
    (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    (tmp_path / folder / f'{meas}+CLIDB_1.json').write_text(json.dumps({'PerformanceLog': None, 'Products': []}))
    with pytest.raises(ValueError, match='0 products'):
        _adapter(tmp_path).record('rain', 'a_hv')


def test_every_count_is_pinned(tmp_path):
    rows = _ten_min('2010-01-01T03:00', 6, 1.0)  # 03:00 .. 03:50
    rows.append(_row('2010-01-01T03:25:00', 1.0))  # off grid
    rows.append(_row('2010-01-01T03:10:00', 2.0))  # conflicts with 03:10
    rows.append(_row('2010-01-02T00:00:00', 4.0))  # lone 00:00
    rows.append(_row('2010-01-02T03:00:00', 4.0, df=73, qa=5))
    _write(tmp_path, 'temp', 'CLIDB_1', rows)
    ad = _adapter(tmp_path)
    ad.record('temp', 'a_hv')
    assert ad.counts['temp'] == {'flag 73/5': 1, 'off grid': 1, 'duplicates': 2, 'lone 00:00': 1, 'kept': 5}


def test_stamps_that_snap_onto_one_slot_are_duplicates(tmp_path):
    # snapping comes before deduplication: 03:09 and 03:10 both become 03:10, with conflicting values
    rows = [_row('2010-01-01T03:00:00', 1.0), _row('2010-01-01T03:09:00', 1.0), _row('2010-01-01T03:10:00', 2.0),
            _row('2010-01-01T03:20:00', 1.0)]  # fmt: skip
    _write(tmp_path, 'temp', 'CLIDB_1', rows)
    t, _v, _q = _adapter(tmp_path).record('temp', 'a_hv')
    assert _stamps(t) == ['2010-01-01T03:00', '2010-01-01T03:20']


def test_the_tables_are_copied_at_construction(tmp_path):
    ids = dict(IDS)
    _write(tmp_path, 'rain', 'CLIDB_1', _ten_min('2010-01-01T03:00', 2, 0.2))
    ad = _adapter(tmp_path, ids=ids)
    ids['a_hv'] = 'CLIDB_9'  # the caller's dict changes afterwards
    t, _v, _q = ad.record('rain', 'a_hv')
    assert t.size == 2


def test_ids_must_name_a_listed_station(tmp_path):
    with pytest.raises(ValueError, match='not a listed station'):
        _adapter(tmp_path, ids={**IDS, 'ghost_hv': 'CLIDB_9'})


def test_a_ref_both_live_and_retired_is_refused(tmp_path):
    with pytest.raises(ValueError, match='both'):
        _adapter(tmp_path, retired={**RETIRED, 'a_hv': STATIONS['a_hv']})


def test_a_stamp_not_in_utc_is_refused(tmp_path):
    rows = _ten_min('2010-01-01T03:00', 2)
    rows[1]['tupleTime'] = rows[1]['tupleTime'].replace('+00:00', '+12:00')
    _write(tmp_path, 'rain', 'CLIDB_1', rows)
    with pytest.raises(ValueError, match='UTC'):
        _adapter(tmp_path).record('rain', 'a_hv')


def test_more_than_one_product_is_refused(tmp_path):
    _write(tmp_path, 'rain', 'CLIDB_1', _ten_min('2010-01-01T03:00', 2), products=2)
    with pytest.raises(ValueError, match='product'):
        _adapter(tmp_path).record('rain', 'a_hv')


def test_the_station_lists_are_copies(tmp_path):
    ad = _adapter(tmp_path)
    ad.stations('rain')['a_hv']['lon'] = 0.0
    ad.retired_stations('rain').clear()
    assert ad.stations('rain')['a_hv']['lon'] == 172.1
    assert 'old_hv' in ad.retired_stations('rain')


def test_the_counts_record_what_was_dropped(tmp_path):
    rows = _ten_min('2010-01-01T23:00', 13, 5.0)
    rows.insert(6, _row('2010-01-02T00:00:00', 7.5, df=73, qa=5))
    rows.append(_row('2010-01-02T03:00:00', 9.0, df=68, qa=2))
    _write(tmp_path, 'temp', 'CLIDB_1', rows)
    ad = _adapter(tmp_path)
    ad.record('temp', 'a_hv')
    ad.record('temp', 'a_hv')  # a cached read is not counted twice
    assert ad.counts['temp'] == {'flag 73/5': 1, 'flag 68/2': 1, 'kept': 13}


def test_series_of_one_station_read_in_turn_are_their_own_and_counted_once(tmp_path):
    # the cache holds one (series, station): a second series must not be served from it, and re-reading the first
    # after it (the file is parsed again) must not count the station twice
    temp = [*_ten_min('2010-01-01T03:00', 6, 5.0), _row('2010-01-01T04:00:00', 9.0, df=68, qa=2)]
    _write(tmp_path, 'temp', 'CLIDB_1', temp)
    _write(tmp_path, 'rain', 'CLIDB_1', _ten_min('2010-01-01T03:00', 4, 0.2))
    ad = _adapter(tmp_path)
    _t, v1, _q = ad.record('temp', 'a_hv')
    t2, v2, _q = ad.record('rain', 'a_hv')
    _t, v3, _q = ad.record('temp', 'a_hv')
    assert np.allclose(v1, 5.0 + 273.15)
    assert t2.size == 4
    assert np.allclose(v2, 0.2)
    assert np.allclose(v3, v1)
    assert ad.counts['temp'] == {'flag 68/2': 1, 'kept': 6}
    assert ad.counts['rain'] == {'kept': 4}


# --- the archive's rain eras through the runner (plan review fenz-archive-plan-1) ---------------------------------

HOURLY_RAIN = {'series': 'rain', 'metadata': {'aggregation_statistic': 'sum', 'frequency_interval': '1h'}}


def _hourly(t, v, slot):
    cfg_mod = types.SimpleNamespace(SLOTS={'rain': {} if slot is None else {'x_hv': slot}})
    t = np.asarray(t, 'datetime64[us]')
    out = runner.dataset_values(cfg_mod, HOURLY_RAIN, 'x_hv', t, np.asarray(v, float), np.full(t.size, np.nan))
    return out[0].astype('datetime64[h]'), out[1]


def _plain_sums(t, v):
    """The hour-labelled plain sum of the readings in (h, h+1]: the right-closed rule, computed without the toolkit."""
    lab = (np.asarray(t, 'datetime64[us]') - np.timedelta64(1, 'us')).astype('datetime64[h]')
    sums = {}
    for h, x in zip(lab, v, strict=True):
        sums[h] = sums.get(h, 0.0) + x
    return sums


def _seam_series():
    # an hourly era (hourly totals stamped at the hour's end), then 10-min logging, as at the archive's era changes
    th = np.arange(np.datetime64('2017-11-30T01:00'), np.datetime64('2017-12-01T01:00'), np.timedelta64(1, 'h'))
    tm = np.arange(np.datetime64('2017-12-01T00:10'), np.datetime64('2017-12-01T12:10'), np.timedelta64(10, 'm'))
    return np.concatenate([th, tm]), np.concatenate([np.full(th.size, 1.0), np.full(tm.size, 0.2)])


def test_hourly_era_rain_with_no_slot_keeps_every_hour_before_a_seam():
    t, v = _seam_series()
    ht, hv = _hourly(t, v, None)
    sums = _plain_sums(t, v)
    era = ht < np.datetime64('2017-12-01T00', 'h')
    # every hour after the first (which has no reading before it) is stored, whole: 23 hourly-era hours, 12 after
    assert int(era.sum()) == 23
    assert int(ht.size) == 35
    assert all(hv[i] == pytest.approx(sums[h]) for i, h in enumerate(ht))


def test_hourly_era_rain_under_a_ten_minute_slot_loses_hours_before_a_seam():
    # the toolkit's behaviour the archive path avoids by passing no slot (fails if the slot machinery changes)
    t, v = _seam_series()
    ht, hv = _hourly(t, v, 600)
    era = ht < np.datetime64('2017-12-01T00', 'h')
    assert int(era.sum()) < 23
    sums = _plain_sums(t, v)
    assert all(hv[i] == pytest.approx(sums[h]) for i, h in enumerate(ht))  # lost, never wrong


def _stray_series():
    # rai_valley_hv's 30-min era with one stray reading (2014-06-18T01:20), raining 0.5 mm per reading
    t = np.arange(np.datetime64('2014-06-17T00:30'), np.datetime64('2014-06-19T00:30'), np.timedelta64(30, 'm'))
    t = np.sort(np.append(t, np.datetime64('2014-06-18T01:20')))
    return t, np.full(t.size, 0.5)


def test_thirty_minute_era_with_a_stray_reading_and_no_slot():
    t, v = _stray_series()
    ht, hv = _hourly(t, v, None)
    sums = _plain_sums(t, v)
    assert all(hv[i] == pytest.approx(sums[h]) for i, h in enumerate(ht))
    assert int(ht.size) == 47  # 48 hours; only the first (no reading before it) is not whole


def test_thirty_minute_era_with_a_stray_reading_under_a_ten_minute_slot_loses_more():
    t, v = _stray_series()
    n_none = _hourly(t, v, None)[0].size
    ht, hv = _hourly(t, v, 600)
    assert ht.size < n_none
    sums = _plain_sums(t, v)
    assert all(hv[i] == pytest.approx(sums[h]) for i, h in enumerate(ht))


def test_an_hourly_to_thirty_minute_seam_with_no_slot():
    th = np.arange(np.datetime64('2014-09-30T01:00'), np.datetime64('2014-10-01T01:00'), np.timedelta64(1, 'h'))
    tm = np.arange(np.datetime64('2014-10-01T00:30'), np.datetime64('2014-10-02T00:30'), np.timedelta64(30, 'm'))
    t = np.concatenate([th, tm])
    v = np.concatenate([np.full(th.size, 1.2), np.full(tm.size, 0.4)])
    ht, hv = _hourly(t, v, None)
    sums = _plain_sums(t, v)
    assert all(hv[i] == pytest.approx(sums[h]) for i, h in enumerate(ht))
    assert int(ht.size) == 47  # 48 hours of readings; the first has no reading before it
