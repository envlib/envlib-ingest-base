#!/usr/bin/env bash
# The baseline for live_check.sh on the released 0.13.0 (from envlib-ingest-wcrc's environment, which installs it from
# PyPI), not each council's own lock: MDC's lock is 0.12.0, whose check refuses a site whose MeasurementList request
# fails, which 0.12.2 changed to "unchecked". Writes <council>.0130.log beside live_check.sh's logs.
#
#   planning/wcrc-clocks/live_check_0130.sh OUT_DIR
set -uo pipefail
out=$(realpath -m "$1")
base=$(realpath "$(dirname "$0")/../..")
wcrc="$base/../envlib-ingest-wcrc"
for c in gdc mdc gwrc tdc trc es; do
    tmp=$(mktemp -d)
    (cd "$base/../envlib-ingest-$c" && UV_PROJECT="$wcrc" uv run python -c 'import envlib_ingest_base as e; print(e.__version__)' > "$out/$c.0130.version" 2>/dev/null
     UV_PROJECT="$wcrc" uv run python ingest.py check --local "$tmp" > "$out/$c.0130.log" 2>&1; echo "exit $?" >> "$out/$c.0130.log")
    rm -rf "$tmp"
    echo "$c done"
done
