#!/usr/bin/env bash
# Plan wcrc-clocks, step 5.2: each live Hilltop council's `check --local` on its own locked toolkit and on this working
# tree (0.14.0). Read-only against the councils' servers (a SiteList per name, a MeasurementList per site); nothing is
# published. Outputs the last line of each (the check's JSON) into OUT_DIR for live_check_compare.py.
#
#   planning/wcrc-clocks/live_check.sh OUT_DIR
set -uo pipefail
out=$(realpath -m "$1")
mkdir -p "$out"
base=$(realpath "$(dirname "$0")/../..")
for c in gdc mdc gwrc tdc trc es; do
    repo="$base/../envlib-ingest-$c"
    tmp=$(mktemp -d)
    (cd "$repo" && uv run python -c 'import envlib_ingest_base as e; print(e.__version__)' > "$out/$c.locked.version" 2>/dev/null
     uv run python ingest.py check --local "$tmp" > "$out/$c.locked.log" 2>&1; echo "exit $?" >> "$out/$c.locked.log")
    (cd "$repo" && UV_PROJECT="$base" uv run python ingest.py check --local "$tmp" > "$out/$c.0140.log" 2>&1
     echo "exit $?" >> "$out/$c.0140.log")
    rm -rf "$tmp"
    echo "$c done"
done
