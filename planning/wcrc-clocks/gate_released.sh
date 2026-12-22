#!/usr/bin/env bash
# WCRC's gate on the released toolkit 0.14.0 (its own uv environment, no UV_PROJECT override), 2026-12-17.
set -uo pipefail
G=~/data/wcrc-gate-2026-12-17b; mkdir -p $G/logs
BASE=~/git/envlib-repos/ingest/envlib-ingest-base; TX=~/git/tethys-repos/tethys-extraction-envlib
cd ~/git/envlib-repos/ingest/envlib-ingest-wcrc
uv run python -c 'import envlib_ingest_base as e; print(e.__version__, e.__file__)' > $G/logs/toolkit.txt
uv run python -m envlib_ingest_base.hilltop_council cache --config config.py --days 62 > $G/logs/cache.log 2>&1 || exit 1
$BASE/planning/tdc-trc/gate_build.sh . $G > $G/logs/gate_build.out 2>&1 || exit 2
uv run python $TX/checks/local_dump.py --config config.py $G/local $G/dump > $G/logs/dump.log 2>&1 || exit 3
mkdir -p $G/dump-no-stage && cp -r $G/dump/raw $G/dump/streamflow.npz $G/dump/precipitation.npz $G/dump-no-stage/
python3 -c "
import json; m=json.load(open('$G/dump/manifest.json')); m['datasets'].pop('gage_height')
m['note']='copy of ../dump without gage_height: WCRC tethys has no stage product'
json.dump(m,open('$G/dump-no-stage/manifest.json','w'),indent=1)"
for a in '' --shift-label --raw-stamps; do PYTHONPATH=. uv run python $BASE/planning/wcrc/raw_mean_check.py $G 2026-10-16T00:00 $a > $G/logs/raw_mean_check$a.log 2>&1; done
PYTHONPATH=. uv run python $BASE/planning/wcrc-clocks/dashboard_anchor.py > $G/logs/dashboard_anchor.log 2>&1
# the stamp is followed by ': pass it as --end', so strip the trailing colon (the first run passed it on and the gate
# refused the --since)
first=$(grep -o 'streamflow: first stamp [0-9T:-]*' $G/logs/create.log | awk '{print $4}' | sed 's/:$//')
cd $TX && uv run --no-project --with xarray --with scipy --with zstandard --with numpy python checks/tethys_fetch.py $G/tethys west-coast-env flow_1h=f3d4b21596f0fd1fdb23ca7a rain_1h=7f68e540eff6cfc80f5dc7e5 > $G/logs/tethys_fetch.log 2>&1
K1="streamflow:137=pinned to bubbler 2; tethys reads bubbler 1"; K2="streamflow:1744=pinned to the encoder; tethys reads bubbler 1"
uv run python checks/compare.py --gate $G/dump-no-stage $G/tethys --since "$first" --known "$K1" --known "$K2" --out $G/gate.json > $G/logs/gate.log 2>&1
echo "first stamp $first"
