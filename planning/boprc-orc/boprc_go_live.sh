#!/usr/bin/env bash
# BOPRC's go-live. PUBLISHES. Run from Mike's machine, after the image is pushed and the secret boprc_toml exists:
#   bash boprc_go_live.sh          create the five datasets (a one-off swarm job on a processor node: BOPRC's server accepts no other
#                                  address), then backfill each one's history from the raw cache here; stops at the first failure
#   bash boprc_go_live.sh check    only check that everything is in place; nothing is published
# Safe to run again: `create` skips a dataset that exists, and a backfill stores only what is missing.
set -euo pipefail
IMAGE=mullenkamp/envlib-ingest-boprc:0.1; JOB=boprc-create; MANAGER=uswest11
G="$HOME/data/boprc-gate-2026-12-25"; LOG="$G/create-live.log"
CACHED_TO=2026-12-25T02:00  # the raw cache holds every series to here; a first stamp after it would leave a hole
DATASETS="streamflow gage_height precipitation streamflow_10min gage_height_10min"
cd "$HOME/git/envlib-repos/ingest/envlib-ingest-boprc"
unset ENVLIB_COMMONS_TOML ENVLIB_MEMBER_TOML
stop() { echo "STOP: $*"; exit 1; }

for f in commons boprc; do [ -f "$HOME/.envlib/$f.toml" ] || stop "~/.envlib/$f.toml is missing"; done
[ -d "$HOME/data/sos-cache/sos.boprc.govt.nz_service" ] || stop "the raw cache is missing"
[[ "$(date -u -d '7 days ago' +%Y-%m-%dT%H:%M)" < "$CACHED_TO" ]] || stop "create would start after the cache ends ($CACHED_TO UTC): pull the cache again first"
for s in commons_toml boprc_toml; do ssh "$MANAGER" "docker secret inspect $s >/dev/null 2>&1" || stop "the swarm has no secret $s"; done
curl -sf "https://hub.docker.com/v2/repositories/${IMAGE%:*}/tags/${IMAGE#*:}" >/dev/null || stop "$IMAGE is not on Docker Hub"
uv sync -q
uv run --no-sync python -c 'import config' || stop "the config does not load here"
echo "checks passed"
if [ "${1:-}" = check ]; then exit 0; fi

echo "== create, on a processor node (about 10 min)"
if ssh "$MANAGER" "docker service inspect $JOB >/dev/null 2>&1"; then stop "the job $JOB exists on the swarm: look at its log, then: ssh $MANAGER docker service rm $JOB"; fi
ssh "$MANAGER" "docker service create -d -q --name $JOB --mode replicated-job --restart-condition none --constraint node.labels.function==processor --secret commons_toml --secret boprc_toml -e ENVLIB_COMMONS_TOML=/run/secrets/commons_toml -e ENVLIB_MEMBER_TOML=/run/secrets/boprc_toml $IMAGE python -u ingest.py create"
while :; do
  sleep 15
  STATE=$(ssh "$MANAGER" "docker service ps $JOB --format '{{.CurrentState}}' | head -1") || { echo "   (no answer from $MANAGER; asking again)"; continue; }
  echo "   $(date -u +%H:%M:%S) $STATE"
  case "$STATE" in Complete*|Failed*|Rejected*|Shutdown*|Orphaned*|Remove*) break ;; esac
done
ssh "$MANAGER" "docker service logs --raw $JOB 2>&1" | tee -a "$LOG"
case "$STATE" in Complete*) ;; *) stop "create did not complete ($STATE); its log is above, and the job $JOB is left on the swarm" ;; esac
ssh "$MANAGER" "docker service rm $JOB" >/dev/null

declare -A END
for d in $DATASETS; do
  END[$d]=$(sed -nE "s/.* INFO $d: first stamp ([0-9T:-]+): pass it.*/\1/p" "$LOG" | head -1)
  [ -n "${END[$d]}" ] || stop "create logged no first stamp for $d; no backfill was run"
  [[ "${END[$d]}" < "$CACHED_TO" ]] || stop "$d starts at ${END[$d]}, after the cache ends; no backfill was run"
done
for d in $DATASETS; do
  echo "== backfill $d, to ${END[$d]}"
  # the site list comes from the saved listing: this machine cannot reach BOPRC's server
  uv run --no-sync python -u assessment/scripts/offline.py ingest.py backfill --dataset "$d" --stations all --end "${END[$d]}" --lease 1800 2>&1 | tee -a "$G/backfill-live.log"
done
echo "ALL DONE"
