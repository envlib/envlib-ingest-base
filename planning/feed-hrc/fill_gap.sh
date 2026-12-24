#!/usr/bin/env bash
# HRC's one wide feed run: fills tethys's hole since 2026-12-10, which the hourly feed's 7-day window cannot reach. WRITES to the
# live bucket hrc-env. Run once, after `hrc-env-raw` is removed and before the feed stack with the hrc service is deployed: two
# writers must never merge into the same chunks. It is feed.py as built into the image, with a copy of transfers.yml whose
# window starts at 2026-12-09T00:00 UTC, and envlib's public API (this machine is not on the swarm's network).
#   bash fill_gap.sh check    everything but the write
#   bash fill_gap.sh          the write
set -euo pipefail
IMAGE=mullenkamp/tethys-extraction-envlib:0.7
FEED="$HOME/git/tethys-repos/tethys-extraction-envlib"; SECRET="$HOME/tethys-feed-secrets/tethys_feed_hrc.yml"
OUT="$HOME/data/hrc-gate-2026-12-24"; WIDE="$OUT/transfers-wide.yml"
HOURS=$(( ( $(date -u +%s) - $(date -u -d 2026-12-09T00:00:00Z +%s) ) / 3600 + 1 ))
sed "s/^window_hours: .*/window_hours: $HOURS/" "$FEED/transfers.yml" > "$WIDE"
grep -qx "window_hours: $HOURS" "$WIDE" || { echo "STOP: the window was not set"; exit 1; }
[ -r "$SECRET" ] || { echo "STOP: no secret file $SECRET (make_secrets.py)"; exit 1; }
SERVICES=$(ssh -o BatchMode=yes uswest11 'docker service ls --format "{{.Name}}"') || { echo "STOP: could not list the swarm's services"; exit 1; }
echo "window: $HOURS h"
for s in hrc-env-raw_task tethys-extraction-envlib_hrc; do
  if grep -qx "$s" <<< "$SERVICES"; then echo "STOP: $s is deployed and writes hrc-env too"; exit 1; fi
done
docker image inspect "$IMAGE" > /dev/null 2>&1 || { echo "STOP: no local image $IMAGE"; exit 1; }
if [ "${1:-}" = check ]; then echo "ready to write"; exit 0; fi
docker run --rm -v "$WIDE:/wide.yml:ro" -v "$SECRET:/secret.yml:ro" "$IMAGE" \
  python -u feed.py --transfer hrc --config /wide.yml --secret /secret.yml --api https://api.envlib.xyz 2>&1 \
  | awk '/encryption key has been generated/ {getline; next} {print; fflush()}' | tee "$OUT/fill-gap.log"
