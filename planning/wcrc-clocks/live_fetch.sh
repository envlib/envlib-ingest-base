#!/usr/bin/env bash
# Plan wcrc-clocks, code review finding 6: live_fetch.py for each live council on 0.13.0 (envlib-ingest-wcrc's PyPI
# environment) and on this working tree (0.14.0), over one window ending END. Read-only.
#   planning/wcrc-clocks/live_fetch.sh END OUT_DIR
set -uo pipefail
end=$1; out=$(realpath -m "$2"); mkdir -p "$out"
base=$(realpath "$(dirname "$0")/../.."); wcrc="$base/../envlib-ingest-wcrc"
for c in gdc mdc gwrc tdc trc es; do
    cd "$base/../envlib-ingest-$c"
    PYTHONPATH=. UV_PROJECT="$wcrc" uv run python "$base/planning/wcrc-clocks/live_fetch.py" "$end" "$out/$c.0130.json" > "$out/$c.0130.log" 2>&1
    PYTHONPATH=. UV_PROJECT="$base" uv run python "$base/planning/wcrc-clocks/live_fetch.py" "$end" "$out/$c.0140.json" > "$out/$c.0140.log" 2>&1
    echo "$c done: $(tail -1 "$out/$c.0130.log" | cut -c1-80) | $(tail -1 "$out/$c.0140.log" | cut -c1-80)"
done
