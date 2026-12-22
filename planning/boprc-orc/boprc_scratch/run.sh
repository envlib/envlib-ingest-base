#!/bin/sh
# Plan step 4.3, inside a throwaway python:3.12-slim container on uswest12 (/work = /tmp/boprc-step43 on the host):
# install the two wheels built from source, then cache 7 days, assess, stations, create --local and update --local.
# Each step's log goes to /work/logs; timings to /work/logs/times.txt.
set -e
mkdir -p /work/logs /work/home
export HOME=/work/home PIP_DISABLE_PIP_VERSION_CHECK=1
python -m venv /tmp/venv
/tmp/venv/bin/pip install -q /work/wheels/thinsos-0.2.0-py3-none-any.whl \
  "/work/wheels/envlib_ingest_base-0.15.0-py3-none-any.whl[hilltop,fenz,sos]" > /work/logs/pip.log 2>&1
/tmp/venv/bin/pip list > /work/logs/pip-list.txt
cd /work/council
step() {
  name=$1; shift
  t0=$(date +%s)
  "$@" > /work/logs/$name.log 2>&1 || { echo "$name FAILED after $(( $(date +%s) - t0 )) s" >> /work/logs/times.txt; exit 1; }
  echo "$name $(( $(date +%s) - t0 )) s" >> /work/logs/times.txt
}
step cache /tmp/venv/bin/python -m envlib_ingest_base.hilltop_council cache --config config.py --days 7 --pause 0
step assess /tmp/venv/bin/python -m envlib_ingest_base.hilltop_council assess --config config.py
step stations /tmp/venv/bin/python -m envlib_ingest_base.hilltop_council stations --config config.py
step create /tmp/venv/bin/python ingest.py create --local /work/local
step update /tmp/venv/bin/python ingest.py update --local /work/local
echo done >> /work/logs/times.txt
