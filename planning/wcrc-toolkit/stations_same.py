"""Step 6.4 of the 0.13.0 plan: every live Hilltop council's station lists, as the adapter gives them, for comparison
between toolkit versions. Run once with 0.12.2 first on the path and once with this tree, then diff the two files.

    PYTHONPATH=<0.12.2 copy> uv run python planning/wcrc-toolkit/stations_same.py OUT_0122.json
    uv run python planning/wcrc-toolkit/stations_same.py OUT_0130.json

Read-only: one SiteList request per series per council.
"""

import json
import pathlib
import sys

import envlib_ingest_base
from envlib_ingest_base import hilltop_council

INGEST = pathlib.Path(__file__).resolve().parents[3]
out = {'version': envlib_ingest_base.__version__}
for c in ('gdc', 'mdc', 'gwrc', 'tdc', 'trc', 'es'):
    config = hilltop_council.load_config(INGEST / f'envlib-ingest-{c}' / 'config.py')
    adapter = hilltop_council.make_adapter(config)
    out[c] = {k: sorted(adapter.stations(k)) for k in config.SERIES}
    print(c, {k: len(v) for k, v in out[c].items()})
pathlib.Path(sys.argv[1]).write_text(json.dumps(out, indent=1))
