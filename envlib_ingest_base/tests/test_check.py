"""`check` (0.12.0): the member key's write probe, each dataset's config id beside the stored one, and the refusal of a
`quality_code` setting that disagrees with the stored dataset. Plan mdc-gaps-plan-1, step 4.

The probe itself is ebooklet's (``S3SessionWriter.writable``: one object PUT and deleted inside the dataset's
namespace); both review arms ran it on S3 fakes. These tests cover the toolkit's use of it, with the member connection
stubbed.
"""

import contextlib
import types

import numpy as np
import pytest

from envlib_ingest_base import runner, tsortho
from envlib_ingest_base.tests.test_runner import T_END, FakeAdapter, make_config


class Session:
    def __init__(self, ok):
        self.ok, self.closed = ok, False

    @property
    def writable(self):
        return self.ok

    def close(self):
        self.closed = True


class Conn:
    def __init__(self, ok, log):
        self.ok, self.log = ok, log

    def open(self, flag):
        self.log.append(flag)
        s = Session(self.ok)
        self.log.append(s)
        return s


def _commons(monkeypatch, tmp_path, ok, stored=None):
    member = {'access_key_id': 'k', 'access_key': 's', 'bucket': 'mdc-env', 'endpoint_url': 'https://s3.example',
              'db_key': 'envlib/mdc-env', 'private': True}  # fmt: skip
    pub = runner.CommonsPublisher({}, member, str(tmp_path))
    log = []
    monkeypatch.setattr(pub, '_member', lambda _cfg: Conn(ok, log))
    monkeypatch.setattr(pub, 'stored_id', lambda cfg: (stored or {}).get(cfg['member_key']))
    return pub, log


def test_check_probes_every_dataset_and_closes_each_session(monkeypatch, tmp_path):
    config = make_config()
    pub, log = _commons(monkeypatch, tmp_path, ok=True)
    out = runner.check(config, FakeAdapter(), now=T_END, publisher=pub)
    sessions = [x for x in log if isinstance(x, Session)]
    assert log.count('w') == len(config.DATASETS) == len(sessions)
    assert all(s.closed for s in sessions)
    assert set(out['ids']) == set(config.DATASETS)
    assert all(v['stored'] is None and v['matches'] is None for v in out['ids'].values())  # nothing created yet


def test_a_key_that_cannot_write_fails_check_naming_the_dataset_and_bucket(monkeypatch, tmp_path):
    pub, log = _commons(monkeypatch, tmp_path, ok=False)
    with pytest.raises(PermissionError, match=r"flow-1h: the member key cannot write to bucket 'mdc-env'"):
        runner.check(make_config(), FakeAdapter(), now=T_END, publisher=pub)
    assert all(s.closed for s in log if isinstance(s, Session))


def test_check_prints_config_and_stored_ids(monkeypatch, tmp_path):
    config = make_config()
    want = runner._config_version_id(config.DATASETS['flow-1h'])
    pub, _log = _commons(monkeypatch, tmp_path, ok=True, stored={'flow-1h': want, 'rain-1h': 'a' * 24})
    ids = runner.check(config, FakeAdapter(), now=T_END, publisher=pub)['ids']
    assert ids['flow-1h'] == {'config': want, 'stored': want, 'matches': True}
    assert ids['rain-1h']['matches'] is False  # an update would refuse it


def test_a_local_check_connects_to_nothing_and_reads_local_ids(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    pub = runner.LocalPublisher(tmp_path)
    assert not hasattr(pub, 'probe')
    assert runner.check(config, adapter, now=T_END, publisher=pub)['ids']['flow-1h']['stored'] is None
    runner.create(config, adapter, pub, 'flow-1h', now=T_END)
    ids = runner.check(config, adapter, now=T_END, publisher=pub)['ids']
    assert ids['flow-1h']['matches'] is True and ids['flow-1h']['stored'] == ids['flow-1h']['config']


def test_main_passes_the_publisher_to_check(monkeypatch, tmp_path):
    toml = tmp_path / 'member.toml'
    toml.write_text('[member]\n')
    monkeypatch.setenv('ENVLIB_MEMBER_TOML', str(toml))
    monkeypatch.setattr(runner.sentry_sdk, 'init', lambda **_k: None)
    seen = {}
    monkeypatch.setattr(runner, 'check', lambda _c, _a, **kw: seen.update(kw) or {})
    assert runner.main(make_config(MEMBER_TOML=str(toml)), FakeAdapter, ['check', '--local', str(tmp_path)]) == 0
    assert isinstance(seen['publisher'], runner.LocalPublisher)


def test_a_local_run_needs_no_member_toml(monkeypatch, tmp_path):
    # 0.13.0: a local dry run reads the member toml for nothing (its Sentry DSN is ignored there), so a new council's
    # gate ran before its toml existed only with a stub (OPEN_WORK "A `--local` run needs a member toml")
    missing = tmp_path / 'no-such.toml'
    monkeypatch.setenv('ENVLIB_MEMBER_TOML', str(missing))
    monkeypatch.setattr(runner.sentry_sdk, 'init', lambda **_k: None)
    monkeypatch.setattr(runner, 'check', lambda _c, _a, **_kw: {})
    config = make_config(MEMBER_TOML=str(missing))
    assert runner.main(config, FakeAdapter, ['check', '--local', str(tmp_path)]) == 0
    with pytest.raises(FileNotFoundError):  # a real run still needs it
        runner.main(config, FakeAdapter, ['check'])


def test_update_and_publish_runs_the_dataset_check_before_the_merge(monkeypatch, tmp_path):
    # the production path of the quality-code refusal (code review mdc-gaps-code-1, finding 6)
    class DS:
        def __init__(self):
            self.attrs = {}

        def __contains__(self, name):
            return False

    @contextlib.contextmanager
    def fake_open(_conn, _path, flag=None, **_kw):  # noqa: ARG001 - open_edataset's signature
        yield DS()

    merged, published = [], []
    monkeypatch.setattr(tsortho, 'open_edataset', fake_open)
    monkeypatch.setattr(tsortho, 'merge_dataset', lambda *_a, **_k: merged.append(1) or {})
    cat = types.SimpleNamespace(publish=lambda *_a, **_k: published.append(1))
    cfg = make_config().DATASETS['flow-1h']  # quality_code True; the stored dataset has no codes
    with pytest.raises(ValueError, match="config's quality_code is True but the stored dataset has no"):
        tsortho.update_and_publish(cat, tmp_path / 'w.cfdb', 'm', 'r', {}, {}, variable='v',
                                   check_dataset=lambda ds: runner._assert_quality_setting(ds, cfg))  # fmt: skip
    assert merged == [] and published == []
    tsortho.update_and_publish(cat, tmp_path / 'w.cfdb', 'm', 'r', {}, {}, variable='v', check_dataset=lambda _ds: None)
    assert merged == [1] and published == [1]


def test_the_commons_stored_id_reads_through_a_temporary_file(monkeypatch, tmp_path):
    member = {'access_key_id': 'k', 'access_key': 's', 'bucket': 'b', 'endpoint_url': 'https://s3.example',
              'db_key': 'envlib/x', 'private': True}  # fmt: skip
    pub = runner.CommonsPublisher({}, member, str(tmp_path))
    cfg = make_config().DATASETS['flow-1h']
    opened = []

    @contextlib.contextmanager
    def fake_open(_conn, path, flag):
        opened.append((path, flag))
        yield types.SimpleNamespace(attrs={'envlib_dataset_version_id': 'abc123'})

    monkeypatch.setattr(runner.cfdb, 'open_edataset', fake_open)
    monkeypatch.setattr(pub, 'exists', lambda _cfg: True)
    assert pub.stored_id(cfg) == 'abc123'
    (path, flag), = opened
    assert flag == 'r' and path != pub._work(cfg) and not path.startswith(str(tmp_path))  # never the update's cache
    monkeypatch.setattr(pub, 'exists', lambda _cfg: False)
    assert pub.stored_id(cfg) is None


def test_a_non_local_check_needs_only_the_member_toml(monkeypatch, tmp_path):
    toml = tmp_path / 'member.toml'
    toml.write_text('[member]\nbucket = "b"\ndb_key = "envlib/x"\nprivate = true\n')
    monkeypatch.setenv('ENVLIB_MEMBER_TOML', str(toml))
    monkeypatch.setenv('ENVLIB_COMMONS_TOML', str(tmp_path / 'absent.toml'))  # 0.11.3's check never read it
    monkeypatch.setattr(runner.sentry_sdk, 'init', lambda **_k: None)
    seen = {}
    monkeypatch.setattr(runner, 'check', lambda _c, _a, **kw: seen.update(kw) or {'ids': {'x': {'matches': False}}})
    assert runner.main(make_config(MEMBER_TOML=str(toml)), FakeAdapter, ['check']) == 1  # an id mismatch fails
    assert isinstance(seen['publisher'], runner.CommonsPublisher) and seen['publisher'].commons == {}


def test_the_probe_names_the_dataset_when_opening_fails(monkeypatch, tmp_path):
    pub, _log = _commons(monkeypatch, tmp_path, ok=True)

    class Refusing:
        def open(self, _flag):
            msg = '403 Forbidden'
            raise OSError(msg)

    monkeypatch.setattr(pub, '_member', lambda _cfg: Refusing())
    with pytest.raises(PermissionError, match=r"flow-1h: the write probe failed on bucket 'mdc-env'.*403 Forbidden"):
        pub.probe(make_config().DATASETS['flow-1h'])


class ProblemAdapter(FakeAdapter):
    def config_problems(self, key):
        msg = f"series {key!r}: site_factors for SiteID '9', which the SiteList does not list"
        return [msg] if key == 'flow' else []


def test_a_config_problem_alarms_in_update_and_refuses_check(monkeypatch, tmp_path):
    # one factored flow site gone from the SiteList must not stop rain or stage (code review mdc-gaps-code-1, finding 2)
    config, adapter = make_config(), ProblemAdapter()
    pub = runner.LocalPublisher(tmp_path)
    adapter.now = T_END - np.timedelta64(24, 'h')
    for name in config.DATASETS:
        runner.create(config, adapter, pub, name, now=adapter.now)
    alarms = []
    monkeypatch.setattr(runner, '_alarm', lambda name, _ref, msg: alarms.append((name, msg)))
    adapter.now = T_END
    assert runner.update(config, adapter, pub, now=T_END) == []  # every dataset ran
    assert alarms == [('config', "series 'flow': site_factors for SiteID '9', which the SiteList does not list")]
    with pytest.raises(ValueError, match="site_factors for SiteID '9'"):
        runner.check(config, adapter, now=T_END)


def test_backfill_all_stations_and_the_history_start_default(monkeypatch, tmp_path, caplog):
    toml = tmp_path / 'member.toml'
    toml.write_text('[member]\n')
    monkeypatch.setenv('ENVLIB_MEMBER_TOML', str(toml))
    monkeypatch.setattr(runner.sentry_sdk, 'init', lambda **_k: None)
    seen = []
    monkeypatch.setattr(runner, 'backfill', lambda _c, _a, _p, name, refs, **kw: seen.append((name, refs, kw)) or {})
    config = make_config(MEMBER_TOML=str(toml), HISTORY_START='2026-10-09T00:00')
    caplog.set_level('INFO')
    for name in ('flow-1h', 'flow-10min'):
        argv = ['backfill', '--dataset', name, '--stations', 'all', '--end', '2026-11-20', '--local', str(tmp_path)]
        assert runner.main(config, FakeAdapter, argv) == 0
    assert seen[0][:2] == ('flow-1h', ['A', 'B', 'C'])  # every usable site of the series
    assert seen[1][:2] == ('flow-10min', ['A', 'B', 'C'])  # the table
    assert seen[0][2]['start'] == '2026-10-09T00:00'
    assert 'defaults to config.HISTORY_START' in caplog.text
    argv = ['backfill', '--dataset', 'flow-1h', '--stations', 'B', '--start', '2026-11-01', '--end', '2026-11-20',
            '--local', str(tmp_path)]  # fmt: skip
    runner.main(config, FakeAdapter, argv)
    assert seen[-1][1:] == (['B'], {'start': '2026-11-01', 'end': '2026-11-20', 'lease': None})
    without = make_config(MEMBER_TOML=str(toml))
    runner.main(without, FakeAdapter, argv[:5] + argv[7:])  # no --start, no HISTORY_START
    assert seen[-1][2]['start'] is None


@pytest.mark.parametrize('stored_codes', [True, False])
def test_update_refuses_a_quality_code_setting_that_disagrees_with_the_stored_dataset(tmp_path, stored_codes):
    config, adapter = make_config(), FakeAdapter()
    cfg = config.DATASETS['flow-1h']
    cfg['quality_code'] = stored_codes
    pub = runner.LocalPublisher(tmp_path)
    adapter.now = T_END - np.timedelta64(24, 'h')
    runner.create(config, adapter, pub, 'flow-1h', now=adapter.now)
    cfg['quality_code'] = not stored_codes
    adapter.now = T_END
    failed = runner.update(config, adapter, pub, now=T_END)
    assert 'flow-1h' in failed
    with pytest.raises(ValueError, match="config's quality_code is"):
        pub.update(cfg, {}, {})


def test_the_commons_publisher_hands_the_quality_check_to_the_merge(monkeypatch, tmp_path):
    seen = {}

    def fake_update_and_publish(*_a, **kw):
        seen.update(kw)
        return {'merge': {}}

    monkeypatch.setattr(runner, 'update_and_publish', fake_update_and_publish)
    monkeypatch.setattr(runner, '_prune', lambda _w: None)
    pub, _log = _commons(monkeypatch, tmp_path, ok=True)
    monkeypatch.setattr(pub, '_cat', lambda: (None, None))
    monkeypatch.setattr(pub, '_assert_not_repointed', lambda _c, _cfg: None)
    cfg = make_config().DATASETS['flow-1h']  # quality_code True
    pub.update(cfg, {}, {})

    class NoCodes:
        def __contains__(self, name):
            return False

    with pytest.raises(ValueError, match='has no'):
        seen['check_dataset'](NoCodes())
