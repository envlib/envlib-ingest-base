"""0.11.2: the catalogue pin (``config.CATALOGUE``, ``load_catalogue``, ``publisher``), the member ``db_url``'s
trailing slash, the re-point check and the stored-id check (plan review fenz-step4-plan-1)."""

import contextlib
import copy

import cfdb
import numpy as np
import pytest
from envlib.catalogue import DatasetRef

from envlib_ingest_base import runner, tsortho
from envlib_ingest_base.tests.test_runner import T_END, FakeAdapter, make_config

CREDS = {'access_key_id': 'k', 'access_key': 's', 'endpoint_url': 'https://e.invalid'}
RESTRICTED = 'envlib-restricted/catalogue'
COMMONS = 'envlib-commons/catalogue'


def _toml(path, section, **kv):
    body = ''.join(f'{k} = "{v}"\n' for k, v in {**CREDS, 'bucket': 'envlib', **kv}.items())
    path.write_text(f'[{section}]\n{body}')
    return path


def _member(tmp_path, monkeypatch):
    m = _toml(tmp_path / 'member.toml', 'member', bucket='own', db_key='envlib/own',
              db_url='https://u.invalid/file/own/envlib/own')  # fmt: skip
    monkeypatch.setenv('ENVLIB_MEMBER_TOML', str(m))
    return m


def _pinned(tmp_path, **over):
    opt = {'env': 'TEST_CATALOGUE_TOML', 'toml': str(tmp_path / 'absent.toml'), 'section': 'catalogue',
           'db_key': RESTRICTED, **over}  # fmt: skip
    return make_config(MEMBER_TOML=str(tmp_path / 'member.toml'), CATALOGUE=opt)


# --- the pin ----------------------------------------------------------------------------------------------------


def test_without_catalogue_the_commons_section_is_read(tmp_path, monkeypatch):
    monkeypatch.setenv('ENVLIB_COMMONS_TOML', str(_toml(tmp_path / 'c.toml', 'commons', db_key=COMMONS)))
    assert runner.load_catalogue(make_config())['db_key'] == COMMONS


def test_a_pinned_catalogue_refuses_the_commons_key_in_a_catalogue_section(tmp_path, monkeypatch):
    # the refusing input reaches the key comparison: the right section, the wrong key (a bare commons.toml
    # would fail on its section name and prove nothing; plan review fenz-step4-plan-1)
    monkeypatch.setenv('TEST_CATALOGUE_TOML', str(_toml(tmp_path / 'r.toml', 'catalogue', db_key=COMMONS)))
    _member(tmp_path, monkeypatch)
    config = _pinned(tmp_path)
    with pytest.raises(runner.CataloguePinError, match='not the pinned'):
        runner.load_catalogue(config)
    with pytest.raises(runner.CataloguePinError):
        runner.publisher(config)


def test_ok_a_pinned_catalogue_with_its_own_key(tmp_path, monkeypatch):
    monkeypatch.setenv('TEST_CATALOGUE_TOML', str(_toml(tmp_path / 'r.toml', 'catalogue', db_key=RESTRICTED)))
    monkeypatch.setenv('INGEST_DATA_DIR', str(tmp_path / 'work'))
    _member(tmp_path, monkeypatch)
    pub = runner.publisher(_pinned(tmp_path))
    assert isinstance(pub, runner.CommonsPublisher)
    assert pub.catalogue_db_key == RESTRICTED  # the pin travels with the publisher, not only through load_catalogue
    assert pub._cat_conn().to_dict()['db_key'] == RESTRICTED
    assert pub.member['db_key'] == 'envlib/own'


def test_the_default_path_is_used_without_the_variable(tmp_path, monkeypatch):
    monkeypatch.delenv('TEST_CATALOGUE_TOML', raising=False)
    _toml(tmp_path / 'r.toml', 'catalogue', db_key=COMMONS)
    with pytest.raises(runner.CataloguePinError):
        runner.load_catalogue(_pinned(tmp_path, toml=str(tmp_path / 'r.toml')))


def test_a_stale_commons_variable_is_ignored_when_a_catalogue_is_pinned(tmp_path, monkeypatch):
    monkeypatch.setenv('ENVLIB_COMMONS_TOML', str(_toml(tmp_path / 'c.toml', 'commons', db_key=COMMONS)))
    monkeypatch.setenv('TEST_CATALOGUE_TOML', str(_toml(tmp_path / 'r.toml', 'catalogue', db_key=RESTRICTED)))
    assert runner.load_catalogue(_pinned(tmp_path))['db_key'] == RESTRICTED


@pytest.mark.parametrize('drop', ['db_key', 'section', 'env', 'toml'])
def test_a_catalogue_option_must_name_all_four(tmp_path, drop):
    config = _pinned(tmp_path)
    del config.CATALOGUE[drop]
    with pytest.raises(ValueError, match=drop):
        runner.load_catalogue(config)


def test_a_directly_built_publisher_refuses_another_catalogue():
    member = dict(CREDS, bucket='own', db_key='envlib/own', db_url='https://u.invalid/envlib/own')
    with pytest.raises(runner.CataloguePinError):
        runner.CommonsPublisher(dict(CREDS, bucket='envlib', db_key=COMMONS), member, 'w', catalogue_db_key=RESTRICTED)
    ok = runner.CommonsPublisher(dict(CREDS, bucket='envlib', db_key=RESTRICTED), member, 'w',
                                 catalogue_db_key=RESTRICTED)  # fmt: skip
    assert ok._cat_conn().to_dict()['db_key'] == RESTRICTED


def test_main_refuses_a_wrong_catalogue_before_any_fetch(tmp_path, monkeypatch):
    monkeypatch.setenv('TEST_CATALOGUE_TOML', str(_toml(tmp_path / 'r.toml', 'catalogue', db_key=COMMONS)))
    _member(tmp_path, monkeypatch)
    monkeypatch.setattr(runner.sentry_sdk, 'init', lambda **_k: None)
    fetched = []

    class Recording(FakeAdapter):
        def fetch(self, *a, **k):
            fetched.append(a)
            return super().fetch(*a, **k)

    with pytest.raises(runner.CataloguePinError):
        runner.main(_pinned(tmp_path), Recording, ['update'])
    assert fetched == []


# --- the member db_url ------------------------------------------------------------------------------------------


@pytest.mark.parametrize('url', ['https://u.invalid/file/ms/envlib', 'https://u.invalid/file/ms/envlib/'])
def test_a_trailing_slash_on_the_member_url_is_ignored(url):
    member = dict(CREDS, bucket='ms', db_key='envlib', db_url=url)
    pub = runner.CommonsPublisher(dict(CREDS, bucket='envlib', db_key=RESTRICTED), member, 'w')
    assert pub._member({'member_key': 'metservice-temperature'}).to_dict()['db_url'] == (
        'https://u.invalid/file/ms/envlib/metservice-temperature'
    )


# --- the re-point check -----------------------------------------------------------------------------------------


class FakeRef:
    def __init__(self, dvid, bucket, db_key):
        self.metadata = {'dataset_version_id': dvid}
        self.entry = {'remote_conn': {'bucket': bucket, 'db_key': db_key}}


class FakeCat:
    def __init__(self, *refs):
        self.datasets = list(refs)


def _publisher(tmp_path):
    member = dict(CREDS, bucket='own', db_key='envlib/own', db_url='https://u.invalid/envlib/own')
    return runner.CommonsPublisher(dict(CREDS, bucket='envlib', db_key=RESTRICTED), member, str(tmp_path))


def test_a_catalogue_entry_at_another_remote_refuses_create_and_update(tmp_path, monkeypatch):
    config = make_config()
    cfg = config.DATASETS['flow-1h']
    dvid = runner._config_version_id(cfg)
    pub = _publisher(tmp_path)
    monkeypatch.setattr(pub, '_cat', lambda: (FakeCat(FakeRef(dvid, 'own', 'envlib/raw-flow')), 'rcg'))
    monkeypatch.setattr(runner, 'build_and_publish', lambda *_a, **_k: pytest.fail('published'))
    monkeypatch.setattr(runner, 'update_and_publish', lambda *_a, **_k: pytest.fail('published'))
    with pytest.raises(ValueError, match='refusing to re-point'):
        pub.create(cfg, {}, {})
    with pytest.raises(ValueError, match='refusing to re-point'):
        pub.update(cfg, {}, {})


def test_ok_the_same_remote_or_another_id_passes(tmp_path):
    config = make_config()
    cfg = config.DATASETS['flow-1h']
    dvid = runner._config_version_id(cfg)
    pub = _publisher(tmp_path)
    for cat in (FakeCat(FakeRef(dvid, 'own', 'envlib/own/flow-1h')), FakeCat(FakeRef('0' * 24, 'x', 'y')), FakeCat()):
        pub._assert_not_repointed(cat, cfg)


# --- the stored-id check ----------------------------------------------------------------------------------------


def _other_owner(cfg):
    other = copy.deepcopy(cfg)
    other['metadata']['owner'] = 'someone-else'
    return other


def test_a_local_update_refuses_a_file_of_another_dataset(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    adapter.now = T_END
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, adapter, pub, 'flow-1h', now=adapter.now)
    cfg = config.DATASETS['flow-1h']
    with pytest.raises(ValueError, match='stored dataset_version_id'):
        pub.update(_other_owner(cfg), {}, {})
    pub.update(cfg, {}, {})  # ok_: its own dataset


def test_a_remote_update_hands_the_stored_id_check_to_the_merge_session(tmp_path, monkeypatch):
    config = make_config()
    cfg = config.DATASETS['flow-1h']
    pub = _publisher(tmp_path)
    monkeypatch.setattr(pub, '_cat', lambda: (FakeCat(), 'rcg'))
    seen = {}

    def fake_update_and_publish(*_a, check_attrs=None, **_k):
        seen['check'] = check_attrs
        return {'merge': {}}

    monkeypatch.setattr(runner, 'update_and_publish', fake_update_and_publish)
    monkeypatch.setattr(runner, '_prune', lambda _w: None)
    pub.update(cfg, {}, {})
    seen['check']({'envlib_dataset_version_id': runner._config_version_id(cfg)})  # ok_
    with pytest.raises(ValueError, match='stored dataset_version_id'):
        seen['check']({'envlib_dataset_version_id': runner._config_version_id(_other_owner(cfg))})


def test_update_and_publish_runs_the_attrs_check_before_the_merge(tmp_path, monkeypatch):
    class DS:
        def __init__(self):
            self.attrs = {'envlib_dataset_version_id': 'stored'}

    @contextlib.contextmanager
    def fake_open(*_a, **_kw):
        yield DS()

    monkeypatch.setattr(tsortho, 'open_edataset', fake_open)
    monkeypatch.setattr(tsortho, 'merge_dataset', lambda *_a, **_k: pytest.fail('merged'))
    work = tmp_path / 'w.cfdb'
    work.write_bytes(b'x')

    def refuse(attrs):
        msg = f"refused {attrs['envlib_dataset_version_id']}"
        raise ValueError(msg)

    with pytest.raises(ValueError, match='refused stored'):
        tsortho.update_and_publish(None, work, 'm', 'r', {}, {}, variable='v', check_attrs=refuse)
    assert not work.exists()  # a refused merge discards the working cache like any failed one


# --- LocalPublisher ---------------------------------------------------------------------------------------------


def test_a_local_publisher_creates_its_directory(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    adapter.now = T_END
    pub = runner.LocalPublisher(tmp_path / 'new' / 'dir')
    runner.create(config, adapter, pub, 'flow-1h', now=adapter.now)
    assert pub.exists(config.DATASETS['flow-1h'])


# --- code review fenz-step4-code-1: the gaps its mutants found ---------------------------------------------------


@pytest.mark.parametrize('near', ['envlib-restricted/catalogue2', 'envlib-restricted', 'envlib-restricted/catalogue/'])
def test_a_near_miss_catalogue_key_refuses(tmp_path, monkeypatch, near):
    monkeypatch.setenv('TEST_CATALOGUE_TOML', str(_toml(tmp_path / 'r.toml', 'catalogue', db_key=near)))
    with pytest.raises(runner.CataloguePinError):
        runner.load_catalogue(_pinned(tmp_path))


def test_a_catalogue_toml_without_a_key_refuses(tmp_path, monkeypatch):
    p = tmp_path / 'r.toml'
    p.write_text('[catalogue]\nbucket = "envlib"\n')
    monkeypatch.setenv('TEST_CATALOGUE_TOML', str(p))
    with pytest.raises(runner.CataloguePinError):
        runner.load_catalogue(_pinned(tmp_path))
    member = dict(CREDS, bucket='own', db_key='envlib/own', db_url='https://u.invalid/envlib/own')
    with pytest.raises(runner.CataloguePinError):
        runner.CommonsPublisher(dict(CREDS, bucket='envlib'), member, 'w', catalogue_db_key=RESTRICTED)


def test_publisher_reads_the_member_toml_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv('TEST_CATALOGUE_TOML', str(_toml(tmp_path / 'r.toml', 'catalogue', db_key=RESTRICTED)))
    monkeypatch.setenv('INGEST_DATA_DIR', str(tmp_path / 'work' / 'deep'))
    _member(tmp_path, monkeypatch)  # ENVLIB_MEMBER_TOML -> member.toml
    config = _pinned(tmp_path)
    config.MEMBER_TOML = str(tmp_path / 'not-there.toml')  # the default, overridden by the variable
    pub = runner.publisher(config)
    assert pub.member['db_key'] == 'envlib/own'
    assert (tmp_path / 'work' / 'deep').is_dir()  # the working directory is created


def test_an_empty_local_directory_refuses(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match='empty --local'):
        runner.publisher(make_config(), '')
    monkeypatch.setattr(runner.sentry_sdk, 'init', lambda **_k: None)
    with pytest.raises(SystemExit):
        config = make_config(MEMBER_TOML=str(_member(tmp_path, monkeypatch)))
        runner.main(config, FakeAdapter, ['create', '--local', ''])


def test_preflight_runs_after_sentry_and_its_refusal_is_reported(tmp_path, monkeypatch):
    toml = tmp_path / 'member.toml'
    toml.write_text('[member]\n[sentry]\ndsn = "https://key@example.invalid/1"\n')
    monkeypatch.setenv('ENVLIB_MEMBER_TOML', str(toml))
    events = []
    monkeypatch.setattr(runner.sentry_sdk, 'init', lambda dsn=None, **_k: events.append(('init', dsn)))
    monkeypatch.setattr(runner.sentry_sdk, 'capture_exception', lambda e=None, **_k: events.append(('capture', e)))
    monkeypatch.setattr(runner.sentry_sdk, 'flush', lambda *_a, **_k: None)

    def refuse(args):
        events.append(('preflight', args.command, args.local))
        msg = "the member toml is not the owner's"
        raise SystemExit(msg)

    adapters = []
    with pytest.raises(SystemExit, match='not the owner'):
        runner.main(make_config(MEMBER_TOML=str(toml)), lambda: adapters.append(1), ['update'], preflight=refuse)
    assert events[0] == ('init', 'https://key@example.invalid/1')
    assert events[1] == ('preflight', 'update', None)
    assert events[2][0] == 'capture' and isinstance(events[2][1], SystemExit)
    assert adapters == []  # refused before the adapter (and any request)


def test_a_bucket_only_difference_is_a_re_point(tmp_path):
    # MetService's base key `envlib` is shared across buckets: the same db_key in another bucket is the realistic case
    cfg = make_config().DATASETS['flow-1h']
    dvid = runner._config_version_id(cfg)
    pub = _publisher(tmp_path)
    with pytest.raises(ValueError, match='refusing to re-point'):
        pub._assert_not_repointed(FakeCat(FakeRef(dvid, 'another-bucket', 'envlib/own/flow-1h')), cfg)


def test_the_re_point_check_reads_real_catalogue_entries(tmp_path):
    cfg = make_config().DATASETS['flow-1h']
    dvid = runner._config_version_id(cfg)
    pub = _publisher(tmp_path)

    def ref(bucket, db_key):
        entry = {'remote_conn': {'bucket': bucket, 'db_key': db_key}, 'user_meta': {'dataset_version_id': dvid}}
        return DatasetRef(dvid, entry, tmp_path)

    pub._assert_not_repointed(FakeCat(ref('own', 'envlib/own/flow-1h')), cfg)  # ok_
    with pytest.raises(ValueError, match='refusing to re-point'):
        pub._assert_not_repointed(FakeCat(ref('own', 'envlib/raw-flow')), cfg)


def test_a_dataset_without_a_stamped_id_refuses():
    cfg = make_config().DATASETS['flow-1h']
    with pytest.raises(ValueError, match='stored dataset_version_id None'):
        runner._assert_stored_id({}, cfg)


def test_a_refused_local_update_writes_nothing(tmp_path):
    config, adapter = make_config(), FakeAdapter()
    adapter.now = T_END
    pub = runner.LocalPublisher(tmp_path)
    runner.create(config, adapter, pub, 'flow-1h', now=adapter.now)
    cfg = config.DATASETS['flow-1h']

    def snapshot():
        with cfdb.open_dataset(pub.path(cfg)) as ds:
            return [str(x) for x in ds['station_ref'].data], np.asarray(ds['time'].data).copy()

    before = snapshot()
    stations = {'Z': {'lon': 178.0, 'lat': -38.0, 'name': 'Zulu'}}
    series = {'Z': (np.array([T_END], 'datetime64[us]'), np.array([1.0]))}
    with pytest.raises(ValueError, match='stored dataset_version_id'):
        pub.update(_other_owner(cfg), stations, series)
    after = snapshot()
    assert after[0] == before[0] and np.array_equal(after[1], before[1])  # the check came before the merge


@pytest.mark.parametrize('kw', [{}, {'allow_prepend': True, 'fill_only': True}])
def test_updates_and_backfills_both_hand_over_the_stored_id_check(tmp_path, monkeypatch, kw):
    cfg = make_config().DATASETS['flow-1h']
    pub = _publisher(tmp_path)
    monkeypatch.setattr(pub, '_cat', lambda: (FakeCat(), 'rcg'))
    seen = {}

    def fake_update_and_publish(*_a, check_attrs=None, **_k):
        seen['check'] = check_attrs
        return {'merge': {}}

    monkeypatch.setattr(runner, 'update_and_publish', fake_update_and_publish)
    monkeypatch.setattr(runner, '_prune', lambda _w: None)
    pub.update(cfg, {}, {}, **kw)
    with pytest.raises(ValueError, match='stored dataset_version_id'):
        seen['check']({'envlib_dataset_version_id': runner._config_version_id(_other_owner(cfg))})
