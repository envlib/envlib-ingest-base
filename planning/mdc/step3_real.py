"""Steps 2-3 on real data: the new assessment on MDC's and GDC's raw caches (read-only; writes nothing to the repos).

MDC: Doctors Creek (9) let back in with its factor 0.001. Compared with each council's committed 10-min tables."""
import importlib.util
import pathlib
import sys

from envlib_ingest_base import hilltop_assess

ING = pathlib.Path('~/git/envlib-repos/ingest').expanduser()
CACHE = '~/data/hilltop-cache'


def load(repo, name):
    sys.path.insert(0, str(ING / repo))
    spec = importlib.util.spec_from_file_location(f'{repo}_{name}', ING / repo / f'{name}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    sys.path.pop(0)
    sys.modules.pop('stations', None)
    return m


for repo, server, as_of, tables, extra in (
    ('envlib-ingest-mdc', 'hydro.marlborough.govt.nz_data.hts', '2026-12-08T00:00', ('FLOW_SUBHOURLY', 'STAGE_SUBHOURLY'),
     {'9'}),
    ('envlib-ingest-gdc', 'hilltop.gdc.govt.nz_data.hts', '2026-12-01T00:00', ('FLOW_10MIN', 'STAGE_10MIN'), set()),
):
    cfg = load(repo, 'config')
    st = load(repo, 'stations')
    s = cfg.SERIES
    groups = {'flow_stage': ((s['flow']['measurement'], s['stage']['measurement']), 'mean'),
              'rain': ((s['rain']['measurement'],), 'sum')}
    usable = (lambda sid, row, u=cfg.usable, x=extra: sid in x or u(sid, row))
    factors = {'Flow': {'9': 0.001}} if repo.endswith('mdc') else {}
    a = hilltop_assess.assess(CACHE, server, groups, candidates=('10min',), as_of=as_of, usable=usable,
                              factors=factors)
    kept = set(a['summary']['flow_stage']['10min']['kept'])
    flow_m, stage_m = s['flow']['measurement'], s['stage']['measurement']
    flow_kept = {sid for sid in kept if flow_m in a['sites'][sid]['measurements']}
    stage_kept = {sid for sid in kept if stage_m in a['sites'][sid]['measurements']}
    t_flow, t_stage = (set(getattr(st, t)) for t in tables)
    rain = [r for site in a['sites'].values() for m, r in site['measurements'].items() if r['group'] == 'rain'
            and site['usable'] and r['active']]
    ev = sum(1 for r in rain if r.get('events'))
    print(f'== {repo}')
    print(f'  flow kept at 10min {len(flow_kept)} (table {len(t_flow)}); added {sorted(flow_kept - t_flow)} '
          f'dropped {sorted(t_flow - flow_kept)}')
    print(f'  stage kept at 10min {len(stage_kept)} (table {len(t_stage)}); added {sorted(stage_kept - t_stage)} '
          f'dropped {sorted(t_stage - stage_kept)}')
    print(f'  usable active rain sites flagged as event logging: {ev} of {len(rain)}')
    if repo.endswith('mdc'):
        r9 = a['sites']['9']['measurements'][flow_m]
        print(f"  Doctors Creek flow: median {r9['median']:.4f} range {r9['min']:.4f}..{r9['max']:.4f} "
              f"factor {r9['factor']}; 10-min start {r9['candidates']['10min']['start']}")
        md = hilltop_assess.to_markdown(a)
        sec = md.split(f'## Values: {flow_m} (flow_stage), largest median first')[1].split('\n\n')[1]
        print('  values table top 3:', *sec.splitlines()[2:5], sep='\n    ')
