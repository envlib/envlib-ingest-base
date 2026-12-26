"""The site assessment, on a cache filled by ``cache_record`` through the fake Hilltop server.

Three sites: Kanakanaia (5-min stage and flow, 1-min rain; licensed; important), Willowflat (10-min
stage; licensed) and an HBRC-style site (5-min stage; no licence, restriction only in Comment).
"""

import json
import shutil

import numpy as np
import pytest

from envlib_ingest_base import hilltop, hilltop_assess
from envlib_ingest_base.hilltop import HilltopSource
from envlib_ingest_base.tests.test_hilltop import KAN, NZST, SERVER, fake  # noqa: F401 - fixture
from envlib_ingest_base.tests.test_intervals import _lossy_ten_minute_gauge

RAIN_DS = (
    '<DataSource Name="Rainfall" Site="x"><NumItems>1</NumItems><TSType>StdSeries</TSType>'
    '<DataType>SimpleTimeSeries</DataType><Interpolation>Incremental</Interpolation>'
    '<From>2026-01-01T00:00:00</From><To>2026-03-01T00:00:00</To><Measurement Name="Rainfall">'
    '<Units>mm</Units><Format>#.#</Format><RequestAs>Rainfall</RequestAs><Item>1</Item></Measurement></DataSource>'
)
SITES = (
    '<?xml version="1.0" ?><HilltopServer><Agency>T</Agency>'
    f'<Site Name="{KAN}"><Latitude>-38.46</Latitude><Longitude>177.88</Longitude><SiteID>423</SiteID>'
    '<DataLicense>CC BY 4.0</DataLicense><RecordingAuthority1>GDC</RecordingAuthority1></Site>'
    '<Site Name="Hikuwai River at Willowflat"><Latitude>-38.29</Latitude><Longitude>178.27</Longitude>'
    '<SiteID>128</SiteID><DataLicense>CC BY 4.0</DataLicense></Site>'
    '<Site Name="HBRC Test Stream"><Latitude>-39.0</Latitude><Longitude>177.5</Longitude><SiteID>999</SiteID>'
    '<Comment>The data belongs to Hawkes Bay Regional Council; rules apply for re-distribution</Comment></Site>'
    '</HilltopServer>'
)
A, B = np.datetime64('2026-01-01T00:00'), np.datetime64('2026-02-05T00:00')
AS_OF = '2026-02-06T00:00'


def local(step_min, a='2026-01-01T12:00', b='2026-02-05T12:00'):
    return np.arange(np.datetime64(a, 's'), np.datetime64(b, 's'), np.timedelta64(step_min, 'm'))


@pytest.fixture
def cache(fake, tmp_path):  # noqa: F811 - the imported fixture
    fake.sitelist = SITES
    fake.measurement_list = fake.measurement_list.replace('</HilltopServer>', RAIN_DS + '</HilltopServer>')
    # Willowflat: 10-min stage beside 5-min flow, so one measurement fits 5 min and the other does not
    for site, m, step in ((KAN, 'Water Level', 5), (KAN, 'Flow', 5), ('Hikuwai River at Willowflat', 'Water Level', 10),
                          ('Hikuwai River at Willowflat', 'Flow', 5),
                          ('HBRC Test Stream', 'Water Level', 5), (KAN, 'Rainfall', 1)):  # fmt: skip
        t = local(step, b='2026-01-15T12:00') if step == 1 else local(step)  # (1-min rain: two weeks is enough)
        fake.series[(site, m)] = (t, np.full(t.size, 0.2), None)
    src = HilltopSource('http://hilltop.example/', 'data.hts')
    jobs = (
        ('Water Level', 'gage_height', 'point'),
        ('Flow', 'streamflow', 'point'),
        ('Rainfall', 'precipitation', 'sum'),
    )
    for m, variable, statistic in jobs:
        rows, _ = src.sites(m)
        hilltop.save_sites(rows, tmp_path, SERVER, m, now='2026-02-05T00:00:00')
        for sid, row in rows.items():
            if (row['SiteName'], m) not in fake.series:
                continue
            mrow = src.measurement(row['SiteName'], m, variable=variable, statistic=statistic)
            hilltop.cache_record(src, sid, row, mrow, tmp_path, start=A, end=B, now='2026-02-05T00:00')
    return tmp_path


def test_assessment_answers_which_sites_each_interval_leaves_out(cache, tmp_path):
    a = hilltop_assess.assess(cache, SERVER, important=['423'], candidates=('1min', '5min', '10min'),
                              as_of=AS_OF)  # fmt: skip
    fs = a['summary']['flow_stage']
    reasons = {g: {x['site_id']: x['reasons'] for x in fs[g]['left_out']} for g in fs}
    assert fs['5min']['kept'] == ['423']
    assert reasons['5min']['128'] == ['does not fit: Water Level']  # its 5-min flow fits; the 10-min stage does not
    # the fake serves every site for every measurement, and no Flow was cached for 999: that is said,
    # not hidden (review hilltop-code-1)
    assert reasons['5min']['999'] == ['no cached record: Flow', 'not usable (licence)']
    assert sorted(fs['10min']['kept']) == ['128', '423']
    assert reasons['1min']['423'] == ['does not fit: Flow, Water Level']
    assert [x['important'] for x in fs['1min']['left_out'] if x['site_id'] == '423'] == [True]
    assert a['summary']['rain']['1min']['kept'] == ['423']  # its record ends 01-15, within 30 days of 02-06

    kan = a['sites']['423']['measurements']['Water Level']
    assert kan['current_interval_s'] == 300
    assert kan['candidates']['5min']['start'] == '2026-01-01'
    assert kan['candidates']['1min']['start'] is None
    assert kan['eras'] == [{'first': '2026', 'last': '2026', 'interval_s': 300.0}]
    assert kan['first'] == str(np.datetime64('2026-01-01T12:00', 'us') - NZST)
    assert kan['active'] is True

    # an old record is inactive
    late = hilltop_assess.assess(cache, SERVER, candidates=('5min',), as_of='2026-04-01T00:00')
    assert {x['site_id']: x['reasons'] for x in late['summary']['flow_stage']['5min']['left_out']}['423'] == [
        'inactive'
    ]

    paths = hilltop_assess.write(a, tmp_path / 'out')
    md = paths['md'].read_text(encoding='utf-8')
    assert '| 5min | 1 | 2 | - |' in md
    assert '| 1min | 0 | 3 | 423 |' in md
    assert '- 999 HBRC Test Stream\n' in md  # an unlicensed site is listed, without the council's notes on it (0.19.0)
    assert 'The data belongs to' not in md + paths['json'].read_text(encoding='utf-8')
    gj = json.loads(paths['geojson'].read_text(encoding='utf-8'))
    props = {f['properties']['site_id']: f['properties'] for f in gj['features']}
    assert props['423']['flow_stage_fits_5min'] is True
    assert props['128']['flow_stage_fits_5min'] is False
    assert props['128']['flow_stage_start_10min'] == '2026-01-01'
    assert props['423']['rain_fits_1min'] is True
    assert props['423']['rain_start_1min'] == '2026-01-01'
    assert json.loads(paths['json'].read_text(encoding='utf-8'))['summary'] == a['summary']


def test_cli_writes_the_three_files(cache, tmp_path, capsys):
    (tmp_path / 'important.txt').write_text('Waipaoa River at Kanakanaia\n', encoding='utf-8')
    hilltop_assess.main(['--cache', str(cache), '--server', SERVER, '--out', str(tmp_path / 'cli'),
                         '--important', str(tmp_path / 'important.txt'), '--as-of', AS_OF,
                         '--groups', '{"stage": [["Water Level"], "point"]}'])  # fmt: skip
    out = capsys.readouterr().out
    assert out.count('\n') == 3
    a = json.loads((tmp_path / 'cli' / 'assessment.json').read_text(encoding='utf-8'))
    assert list(a['groups']) == ['stage']
    assert a['sites']['423']['important'] is True


def test_a_measurement_with_no_cached_record_is_a_reason_not_an_omission(cache):
    # review hilltop-code-1 (Fable): with two records removed, site 128 flipped from "does not fit"
    # to kept and the unlicensed site vanished from the counts
    for sid in ('128', '999'):
        shutil.rmtree(hilltop.site_dir(cache, SERVER, 'Water Level', sid))
    a = hilltop_assess.assess(cache, SERVER, candidates=('5min',), as_of=AS_OF)
    left = {x['site_id']: x['reasons'] for x in a['summary']['flow_stage']['5min']['left_out']}
    assert left['128'] == ['no cached record: Water Level']
    assert left['999'] == ['no cached record: Flow, Water Level', 'not usable (licence)']  # (999 never had Flow cached)
    assert a['summary']['flow_stage']['5min']['kept'] == ['423']


def test_an_assessment_with_no_site_list_is_refused(cache):
    with pytest.raises(ValueError, match='no SiteList saved under'):
        hilltop_assess.assess(cache, 'data.hts', candidates=('5min',), as_of=AS_OF)  # the round-1 key


def test_measurement_names_match_regardless_of_case(cache):
    groups = {'stage': (('WATER LEVEL',), 'point')}
    a = hilltop_assess.assess(cache, SERVER, groups, candidates=('5min',), as_of=AS_OF)
    assert a['summary']['stage']['5min']['kept'] == ['423']


def test_rain_is_measured_at_each_stations_current_interval(cache):
    a = hilltop_assess.assess(cache, SERVER, candidates=('5min',), as_of=AS_OF)
    assert a['sites']['423']['measurements']['Rainfall']['slot_s'] == 60
    assert a['sites']['423']['measurements']['Water Level']['slot_s'] is None  # a point product is not marked


def test_rain_is_marked_at_the_stations_own_interval(fake, tmp_path):  # noqa: F811 - the imported fixture
    # F4/F5: a lossy 10-min gauge (Wharerata's real stamps, August 2023) measures 1.0 at 30 min only
    # when the assessment marks it at its own interval
    t_utc, _v = _lossy_ten_minute_gauge()
    fake.sitelist = SITES
    fake.measurement_list = fake.measurement_list.replace('</HilltopServer>', RAIN_DS + '</HilltopServer>')
    local = (t_utc + NZST).astype('datetime64[s]')
    fake.series[(KAN, 'Rainfall')] = (local, np.full(local.size, 0.1), None)
    src = HilltopSource('http://hilltop.example/', 'data.hts')
    rows, _ = src.sites('Rainfall')
    hilltop.save_sites(rows, tmp_path, SERVER, 'Rainfall', now='2023-10-01T00:00:00')
    mrow = src.measurement(KAN, 'Rainfall', variable='precipitation', statistic='sum')
    hilltop.cache_record(src, '423', rows['423'], mrow, tmp_path, start=np.datetime64('2023-07-01'),
                         end=np.datetime64('2023-10-01'), now='2023-11-01')  # fmt: skip
    a = hilltop_assess.assess(tmp_path, SERVER, {'rain': (('Rainfall',), 'sum')}, candidates=('30min',),
                              as_of='2023-10-01')  # fmt: skip
    m = a['sites']['423']['measurements']['Rainfall']
    assert m['slot_s'] == 600
    aug = {r['month']: r['stored_frac'] for r in m['candidates']['30min']['monthly']}['2023-08']
    assert aug == pytest.approx(1.0, abs=1e-3)


def test_values_table_and_map_show_each_site_median_with_its_factor(cache):
    a = hilltop_assess.assess(cache, SERVER, candidates=('5min',), as_of=AS_OF, factors={'Flow': {'128': 0.001}})
    flow = a['sites']['128']['measurements']['Flow']
    assert (flow['median'], flow['factor']) == (pytest.approx(0.0002), 0.001)  # the factor applied, as the adapter does
    assert a['sites']['423']['measurements']['Flow']['median'] == pytest.approx(0.2)
    md = hilltop_assess.to_markdown(a)
    section = md.split('## Values: Flow (flow_stage), largest median first')[1].split('##')[0]
    rows = [r for r in section.splitlines() if r.startswith('| 0')]
    # largest median first (SiteID order would put 128 first)
    assert rows[0].split(' | ')[3] == '423' and rows[-1].split(' | ')[3] == '128'
    assert rows[-1].rstrip(' |').endswith('0.001')
    props = {f['properties']['site_id']: f['properties'] for f in hilltop_assess.to_geojson(a)['features']}
    assert props['128']['flow_median'] == pytest.approx(0.0002) and props['128']['flow_factor'] == 0.001
    assert props['423']['water_level_max'] == pytest.approx(0.2) and 'flow_factor' not in props['423']


def test_event_logging_is_flagged_with_its_evidence(fake, tmp_path):  # noqa: F811 - the imported fixture
    fake.sitelist = SITES
    fake.measurement_list = fake.measurement_list.replace('</HilltopServer>', RAIN_DS + '</HilltopServer>')
    # Kanakanaia logs each 0.5 mm tip at an arbitrary second with an hourly 0 (MDC's gauges); Willowflat reports
    # 10-min totals stamped 72 s late (a slot gauge whose clock is off: still slot totals); a 4-h silence at both
    hb = local(60)
    hb = hb[(hb < np.datetime64('2026-01-10T02:00')) | (hb >= np.datetime64('2026-01-10T06:00'))]
    tips = np.datetime64('2026-01-05T03:00:07', 's') + np.arange(40) * np.timedelta64(613, 's')
    t = np.sort(np.concatenate([hb, tips]))
    fake.series[(KAN, 'Rainfall')] = (t, np.where(np.isin(t, tips), 0.5, 0.0), None)
    slot = local(10) + np.timedelta64(72, 's')
    # with a few council edits stamped off the slot (about a fifth of its wet readings sit off the spacing)
    edits = np.datetime64('2026-01-20T00:00:31', 's') + np.arange(120) * np.timedelta64(3600, 's')
    sv = np.where(np.arange(slot.size) % 4 == 0, 0.2, 0.0)
    order = np.argsort(np.concatenate([slot, edits]), kind='stable')
    slot, sv = np.concatenate([slot, edits])[order], np.concatenate([sv, np.full(edits.size, 0.2)])[order]
    fake.series[('Hikuwai River at Willowflat', 'Rainfall')] = (slot, sv, None)
    src = HilltopSource('http://hilltop.example/', 'data.hts')
    rows, _ = src.sites('Rainfall')
    hilltop.save_sites(rows, tmp_path, SERVER, 'Rainfall', now='2026-02-05T00:00:00')
    for sid in ('423', '128'):
        mrow = src.measurement(rows[sid]['SiteName'], 'Rainfall', variable='precipitation', statistic='sum')
        hilltop.cache_record(src, sid, rows[sid], mrow, tmp_path, start=A, end=B, now='2026-02-05T00:00')
    a = hilltop_assess.assess(tmp_path, SERVER, {'rain': (('Rainfall',), 'sum')}, candidates=('10min',),
                              as_of=AS_OF)  # fmt: skip
    kan, wil = (a['sites'][s]['measurements']['Rainfall'] for s in ('423', '128'))
    assert kan['events'] is True and kan['event_share'] > 0.9
    assert (kan['heartbeat_s'], kan['tip_sizes']) == (3600.0, [[0.5, 40]])
    assert kan['silences_over_h'] == {'1': 1, '2': 1, '3': 1}  # the 4-h silence (heartbeats 02:00-05:00 missing)
    assert wil['events'] is False and 0.05 < wil['event_share'] < hilltop_assess.EVENT_SHARE_FLAG
    md = hilltop_assess.to_markdown(a)
    assert '## Event logging: rain (1 of 2 sites log each tip)' in md
    assert '| 423 | Kanakanaia at Tutamoe Rd | Rainfall | events |' in md.replace(KAN, 'Kanakanaia at Tutamoe Rd')
    props = {f['properties']['site_id']: f['properties'] for f in hilltop_assess.to_geojson(a)['features']}
    assert props['423']['rainfall_events'] is True and props['128']['rainfall_events'] is False


def test_an_event_gauge_is_judged_at_its_subhourly_interval_by_the_event_fit(fake, tmp_path):  # noqa: F811
    # 0.13.0: Kanakanaia logs 0.5 mm tips at arbitrary seconds with a 0 every 5 min, stamped 2 min 30 s off the grid
    # (a logger clock offset); Willowflat has the same tips with an hourly 0. The slot fit reads each 0 as a 5-min
    # total straddling a 10-min boundary and stores nothing at Kanakanaia; tips and heartbeats are instants, so the
    # event fit keeps every interval there, and almost none at Willowflat (an hourly heartbeat cannot vouch for 10 min)
    fake.sitelist = SITES
    fake.measurement_list = fake.measurement_list.replace('</HilltopServer>', RAIN_DS + '</HilltopServer>')
    rng = np.random.default_rng(5)
    tips = np.unique(np.datetime64('2026-01-01T12:00', 's') + rng.integers(0, 34 * 86400, 900).astype('timedelta64[s]'))
    for site, hb in ((KAN, local(5) + np.timedelta64(150, 's')), ('Hikuwai River at Willowflat', local(60))):
        t = np.concatenate([hb, tips[~np.isin(tips, hb)]])
        v = np.concatenate([np.zeros(hb.size), np.full(t.size - hb.size, 0.5)])
        o = np.argsort(t, kind='stable')
        fake.series[(site, 'Rainfall')] = (t[o], v[o], None)
    src = HilltopSource('http://hilltop.example/', 'data.hts')
    rows, _ = src.sites('Rainfall')
    hilltop.save_sites(rows, tmp_path, SERVER, 'Rainfall', now='2026-02-05T00:00:00')
    for sid in ('423', '128'):
        mrow = src.measurement(rows[sid]['SiteName'], 'Rainfall', variable='precipitation', statistic='sum')
        hilltop.cache_record(src, sid, rows[sid], mrow, tmp_path, start=A, end=B, now='2026-02-05T00:00')
    groups = {'rain': (('Rainfall',), 'sum')}
    events = {'Rainfall': {'freq': '10min', 'max_gap': '10min', 'live_gap': '3h'}}
    a = hilltop_assess.assess(tmp_path, SERVER, groups, candidates=('5min', '10min'), as_of=AS_OF, events=events)
    kan, wil = (a['sites'][s]['measurements']['Rainfall']['candidates'] for s in ('423', '128'))
    assert kan['10min']['start'] is not None and kan['10min']['latest_stored_frac'] > 0.99
    assert kan['10min']['rule'] == 'events at max_gap 10min'
    assert wil['10min']['start'] is None and wil['10min']['latest_stored_frac'] < 0.2
    assert 'rule' not in kan['5min']  # the other candidates keep the slot fit
    assert a['summary']['rain']['10min']['kept'] == ['423']
    slot = hilltop_assess.assess(tmp_path, SERVER, groups, candidates=('10min',), as_of=AS_OF)
    assert slot['sites']['423']['measurements']['Rainfall']['candidates']['10min']['start'] is None  # the slot fit


def test_a_site_is_judged_only_on_the_measurement_chosen_for_it(cache):
    # 0.13.0: Willowflat serves 10-min stage (does not fit 5 min) and 5-min flow; chosen under Flow only, its stage is
    # not measured, so it is kept at 5 min; Kanakanaia, chosen under both, is judged on both as before
    groups = {'flow_stage': (('Water Level', 'Flow'), 'point')}
    a = hilltop_assess.assess(cache, SERVER, groups, candidates=('5min',), as_of=AS_OF,
                              chosen={'Water Level': {'423', '999'}, 'Flow': {'423', '128'}})  # fmt: skip
    assert set(a['sites']['128']['measurements']) == {'Flow'}
    assert '128' in a['summary']['flow_stage']['5min']['kept']
    assert set(a['sites']['423']['measurements']) == {'Water Level', 'Flow'}
    unchosen = hilltop_assess.assess(cache, SERVER, groups, candidates=('5min',), as_of=AS_OF)
    assert '128' not in unchosen['summary']['flow_stage']['5min']['kept']


def test_a_measurement_a_series_excludes_is_not_assessed_for_that_site(cache):
    # 0.12.1: Willowflat's 10-min stage does not fit 5 min; with its stage excluded by config (as GWRC's lake levels
    # are) the site is judged on its 5-min flow alone, and the excluded measurement is named, never measured
    base = hilltop_assess.assess(cache, SERVER, candidates=('5min',), as_of=AS_OF)
    assert '128' not in base['summary']['flow_stage']['5min']['kept']
    a = hilltop_assess.assess(cache, SERVER, candidates=('5min',), as_of=AS_OF, excluded={'Water Level': {'128'}})
    assert '128' in a['summary']['flow_stage']['5min']['kept']
    assert 'Water Level' not in a['sites']['128']['measurements'] and 'Flow' in a['sites']['128']['measurements']
    assert a['sites']['128']['excluded'] == {'Water Level': 'flow_stage'}
    assert a['excluded'] == {'Water Level': ['128']}
    # a site whose every measurement in the group is excluded is left out, with the reason
    b = hilltop_assess.assess(cache, SERVER, candidates=('5min',), as_of=AS_OF,
                              excluded={'Water Level': {'128'}, 'Flow': {'128'}})  # fmt: skip
    left = {x['site_id']: x['reasons'] for x in b['summary']['flow_stage']['5min']['left_out']}
    assert left['128'] == ['excluded by config: Flow, Water Level']


def test_a_council_usable_rule_replaces_the_licence_test(cache):
    # 999 has no DataLicense: by default it is not usable; a council's rule can accept it, and can refuse
    # a licensed site (423) as third-party
    a = hilltop_assess.assess(cache, SERVER, candidates=('5min',), as_of=AS_OF,
                              usable=lambda sid, _row: sid == '999')  # fmt: skip
    left = {x['site_id']: x['reasons'] for x in a['summary']['flow_stage']['5min']['left_out']}
    assert 'not usable (site rule)' not in left.get('999', [])
    assert 'not usable (site rule)' in left['423']  # the rule's words, not the licence's (0.12.0)
    assert a['sites']['999']['usable'] and not a['sites']['423']['usable']
    md = hilltop_assess.to_markdown(a)
    assert "Usable sites: the council's site rule." in md and 'Licences accepted' not in md
    assert '## Sites not usable (site rule)' in md
    default = hilltop_assess.assess(cache, SERVER, candidates=('5min',), as_of=AS_OF)
    assert 'not usable (licence)' in {r for x in default['summary']['flow_stage']['5min']['left_out']
                                      for r in x['reasons']}  # fmt: skip
    assert 'Licences accepted: CC BY 4.0.' in hilltop_assess.to_markdown(default)
