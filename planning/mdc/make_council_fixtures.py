"""Write the step-5 fixtures (envlib_ingest_base/tests/data/councils/) from sources that do not go through the
toolkit's new helpers (plan mdc-gaps-plan-1, step 5; read-only except the fixture files):

- ``{gdc,mdc}_datasets.json``: the councils' dataset definitions (below);
- ``site_rules.json``: each council's saved SiteLists (trimmed), the sites its own ``config.usable`` accepts, and
  the ``hilltop.site_rule`` arguments stating the same decisions;
- ``gdc_assessment.json.gz`` and ``gdc_stations.py.txt``: GDC's committed assessment and stations.py.

The datasets:

- GDC: the live repo's config.DATASETS as it stands (its six dataset ids equal the six live catalogue entries,
  checked 2026-12-08).
- MDC: the held repo's config.DATASETS (flow and stage, hourly and 10-min) plus its hourly rain from the 2026-12-08
  gate build (~/data/mdc-gate-2026-12-08/mdc-local/mdc-precipitation.cfdb): metadata from the file's attrs, units,
  standard name and bounds from its variable attrs, precision from its dtype. That file was built by MDC's config
  of the morning of 2026-12-08, before rain was taken out of it.

Each subhourly station table is replaced by its stations.py name under the helper's naming (``FLOW_10MIN``; MDC's
``FLOW_SUBHOURLY`` and ``STAGE_SUBHOURLY`` are renamed by the move onto the helper), so the fixtures pin everything
but the generated tables.

    uv run python planning/mdc/make_council_fixtures.py
"""

import gzip
import importlib.util
import json
import pathlib
import shutil
import sys

from cfdb import open_dataset

ING = pathlib.Path('~/git/envlib-repos/ingest').expanduser()
OUT = ING / 'envlib-ingest-base' / 'envlib_ingest_base' / 'tests' / 'data' / 'councils'
GATE_RAIN = pathlib.Path('~/data/mdc-gate-2026-12-08/mdc-local/mdc-precipitation.cfdb').expanduser()
RENAME = {'FLOW_SUBHOURLY': 'FLOW_10MIN', 'STAGE_SUBHOURLY': 'STAGE_10MIN'}


def load(repo):
    d = ING / repo
    sys.path.insert(0, str(d))
    sys.modules.pop('stations', None)
    spec = importlib.util.spec_from_file_location(f'{repo}_config', d / 'config.py')
    cfg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cfg)
    st = sys.modules['stations']
    sys.path.pop(0)
    return cfg, st


def plain(datasets, stations):
    out = {}
    for name, cfg in datasets.items():
        c = dict(cfg)
        if c['stations'] is not None:
            names = [a for a in dir(stations) if a.isupper() and getattr(stations, a) is c['stations']]
            assert len(names) == 1, (name, names)
            c['stations'] = RENAME.get(names[0], names[0])
        out[name] = c
    return out


def gate_rain():
    with open_dataset(str(GATE_RAIN)) as ds:
        a = {k.removeprefix('envlib_'): v for k, v in ds.attrs.items() if k.startswith('envlib_')}
        var = ds['precipitation']
        va, prec = dict(var.attrs), var.dtype.precision
    for k in ('dataset_version_id', 'dataset_id'):
        a.pop(k)
    keep = ('feature', 'variable', 'method', 'product_code', 'processing_level', 'owner', 'aggregation_statistic',
            'frequency_interval', 'utc_offset', 'spatial_resolution', 'version', 'license', 'attribution',
            'description')  # fmt: skip
    assert set(a) <= set(keep), sorted(set(a) - set(keep))
    return {'series': 'rain', 'metadata': {k: a.get(k) for k in keep}, 'variable': 'precipitation',
            'units': va['units'], 'standard_name': va['standard_name'],
            'encoding': {'precision': prec, 'min_value': va['valid_min'], 'max_value': va['valid_max']},
            'member_key': 'mdc-precipitation', 'stations': None, 'quality_code': True}  # fmt: skip


CACHE = pathlib.Path('~/data/hilltop-cache').expanduser()
FIELDS = ('SiteName', 'DataLicense', 'RecordingAuthority1')


def site_rule_case(cfg, server, kwargs):
    """The council's saved SiteLists (trimmed to the fields a rule reads), the sites its own ``usable`` accepts, and
    the site_rule arguments that state the same decisions."""
    rows, usable = {}, {}
    for d in sorted((CACHE / server).iterdir()):
        files = sorted(d.glob('sites-*.json')) if d.is_dir() else []
        if not files:
            continue
        sl = json.loads(files[-1].read_text(encoding='utf-8'))
        rows[d.name] = {sid: {k: r.get(k) for k in FIELDS} for sid, r in sl.items()}
        usable[d.name] = sorted(sid for sid, r in sl.items() if cfg.usable(sid, r))
    return {'kwargs': kwargs, 'rows': rows, 'usable': usable}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    gdc, gst = load('envlib-ingest-gdc')
    (OUT / 'gdc_datasets.json').write_text(json.dumps(plain(gdc.DATASETS, gst), indent=1) + '\n', encoding='utf-8')
    mdc, mst = load('envlib-ingest-mdc')
    m = plain(mdc.DATASETS, mst)
    m['precipitation'] = gate_rain()
    order = ['streamflow', 'gage_height', 'precipitation', 'streamflow_10min', 'gage_height_10min']
    (OUT / 'mdc_datasets.json').write_text(json.dumps({k: m[k] for k in order}, indent=1) + '\n', encoding='utf-8')
    rules = {
        'gdc': site_rule_case(gdc, 'hilltop.gdc.govt.nz_data.hts', {
            'licences': list(gdc.LICENCES), 'unlicensed': sorted(gdc.GDC_UNLICENSED),
            'excluded': sorted(gdc.THIRD_PARTY)}),
        'mdc': site_rule_case(mdc, 'hydro.marlborough.govt.nz_data.hts', {
            'authorities': list(mdc.MDC_AUTHORITIES), 'unattributed': sorted(mdc.MDC_UNATTRIBUTED),
            'excluded': sorted(mdc.EXCLUDED), 'name_patterns': [mdc.BORE.pattern, '^' + mdc.LAKE]}),
    }  # fmt: skip
    (OUT / 'site_rules.json').write_text(json.dumps(rules, indent=1) + '\n', encoding='utf-8')
    # GDC's committed assessment and stations.py: the generator must rebuild the latter byte for byte
    with gzip.open(OUT / 'gdc_assessment.json.gz', 'wt', encoding='utf-8') as f:
        f.write((ING / 'envlib-ingest-gdc' / 'assessment' / 'assessment.json').read_text(encoding='utf-8'))
    shutil.copyfile(ING / 'envlib-ingest-gdc' / 'stations.py', OUT / 'gdc_stations.py.txt')
    print(sorted(gdc.DATASETS), sorted(m), {c: {k: len(v) for k, v in r['usable'].items()} for c, r in rules.items()})


if __name__ == '__main__':
    main()
