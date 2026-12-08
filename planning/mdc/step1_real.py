"""Step 1 on real data: the toolkit's event sum through runner.dataset_values over MDC's whole rain cache, against
the prototype (planning/mdc/event_sum_proto.py) and with every stored hour's quality code (read-only)."""
import importlib.util
import pathlib
import types

import numpy as np

from envlib_ingest_base import hilltop, runner

C = pathlib.Path('~/data/hilltop-cache').expanduser()
S = 'hydro.marlborough.govt.nz_data.hts'
spec = importlib.util.spec_from_file_location(
    'proto', pathlib.Path('~/git/envlib-repos/ingest/envlib-ingest-base/planning/mdc/event_sum_proto.py').expanduser())
proto = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proto)

meta = {'aggregation_statistic': 'sum', 'frequency_interval': '1h'}
cfg = {'series': 'rain', 'metadata': meta, 'quality_code': True}
config = types.SimpleNamespace(SERIES={'rain': {'statistic': 'sum', 'logging': 'events', 'max_gap': '2h'}},
                               DATASETS={'p': cfg}, SLOTS={}, LEAD_HOURS=2)
hours = wet = differ = nan_codes = 0
mm = 0.0
codes_seen = {}
for d in sorted((C / S / 'rainfall').iterdir()):
    if not d.is_dir():
        continue
    t, v, q = hilltop.read_record(C, S, 'Rainfall', d.name)
    tt, vv, ex = runner.dataset_values(config, cfg, d.name, t, v, q)
    pr = proto.event_sum(t, v, 2 * 3_600_000_000)
    got = dict(zip(tt.astype('int64').tolist(), vv.tolist(), strict=True))
    differ += sum(1 for k in set(got) | set(pr) if k not in got or k not in pr or abs(got[k] - pr[k]) > 1e-9)
    hours += tt.size
    wet += int((vv > 0).sum())
    mm += float(vv.sum())
    c = ex['quality_code']
    nan_codes += int(np.isnan(c).sum())
    for x in np.unique(c[np.isfinite(c)]):
        codes_seen[float(x)] = codes_seen.get(float(x), 0) + int((c == x).sum())
print(f'hours {hours} wet {wet} mm {mm:.1f} differ_from_prototype {differ} nan_codes {nan_codes} codes {codes_seen}')
