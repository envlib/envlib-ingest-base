# Run times on the production swarm, 2026-12-09 (UTC)

Read-only, 2026-12-09 about 06:35 UTC. Source: `docker inspect -f "{{.CreatedAt}} {{.Status.Timestamp}} {{.Status.State}}"`
for the envlib services' kept tasks (their per-task logs could not be read). For the others, the first and last
timestamps of each kept task's log (`docker service logs --timestamps --raw <task>`). The swarm keeps the last 3 to 5
tasks per service. swarm-cronjob reads schedules in fixed UTC+12, so a cron minute is the UTC minute.

## envlib ingest runs (publish to envlib; the feed reads these through the envlib API)

| service | cron | task created | task finished | state |
|---|---|---|---|---|
| gwrc-env-envlib | 30 * * * * | 06:30:00 | (running at 06:35) | running |
| gwrc-env-envlib | | 05:30:00 | 05:44:35 | complete |
| gwrc-env-envlib | | 04:30:00 | 04:42:29 | complete (first live run) |
| mdc-env-envlib | 39 * * * * | 05:39:00 | 05:44:23 | complete |
| mdc-env-envlib | | 04:39:00 | 04:44:32 | complete |
| mdc-env-envlib | | 03:39:00 | 03:44:47 | complete |
| mdc-env-envlib | | 02:39:00 | 02:44:30 | complete |
| mdc-env-envlib | | 01:39:00 | 01:44:43 | complete |
| gdc-env-envlib | 35 * * * * | 05:35:00 | 05:39:18 | complete |
| gdc-env-envlib | | 04:35:00 | 04:39:27 | complete |
| gdc-env-envlib | | 03:35:00 | 03:39:13 | complete |
| gdc-env-envlib | | 02:35:00 | 02:39:05 | complete |
| gdc-env-envlib | | 01:35:00 | 01:39:06 | complete |

Deep runs (7-day window) happen once a day at `DEEP_UTC_HOUR`: GDC 12, MDC 13, GWRC 14 (each repo's config.py).
None of MDC's or GWRC's deep runs had happened yet when this was taken; their durations are unknown.

**Added about 18:00 UTC the same day** (same method, the kept tasks from 13:30 to 17:44):

| service | task created | task finished | note |
|---|---|---|---|
| gwrc-env-envlib | 13:30:00 | 13:42:07 | |
| gwrc-env-envlib | 14:30:00 | 14:44:39 | deep run (`DEEP_UTC_HOUR` 14) |
| gwrc-env-envlib | 15:30:00, 16:30:00, 17:30:00 | 15:43:02, 16:41:58, 17:42:17 | |
| mdc-env-envlib | 13:39:00 | 13:48:02 | deep run (`DEEP_UTC_HOUR` 13) |
| mdc-env-envlib | 14:39:00 to 17:39:00 | 14:44:27, 15:44:12, 16:44:28, 17:44:21 | |
| gdc-env-envlib | 13:35:00 to 17:35:00 | 13:38:57 to 17:39:30 | |

The latest end of the day's runs is MDC's deep run at 13:48:02, so a feed at :47 waits about 2 minutes on that hour.
`WAIT_MINUTES` stays 30 (feed.py): a wide margin for GWRC's server, which has failed requests in bursts.

The envlib API's catalogue (`GET https://api.envlib.xyz/catalogue?owner=gwrc`) at about 06:40 UTC showed the 05:30
GWRC run's datasets with `modified_at` 05:33:31, 05:37:26, 05:43:39, 05:44:04 and 05:44:29; MDC's 05:39 run's
datasets 05:41:29 to 05:44:19.

## tethys writers and readers

| service | cron | log first | log last | state |
|---|---|---|---|---|
| tethys-extraction-envlib_gdc (the feed) | 45 * * * * | 05:45:05 | 05:46:29 | complete |
| | | 04:45:05 | 04:46:40 | complete |
| | | 03:45:02 | 03:46:20 | complete |
| | | 02:45:05 | 02:46:24 | complete |
| | | 01:45:02 | 01:46:20 | complete |
| mdc-env-raw (old MDC extraction, writes gwrc-env) | 33 * * * * | 06:33:03 | (running) | running |
| | | 05:33:03 | 05:44:37 | complete |
| | | 04:33:04 | 04:44:33 | complete |
| | | 03:33:04 | 03:36:47 | failed (exit 1) |
| | | 02:33:03 | 02:36:43 | failed (exit 1) |
| gwrc-env-raw (old GWRC extraction, writes gwrc-env) | 40 * * * * | 05:40:04 | 05:53:14 | complete |
| | | 04:40:04 | 04:52:41 | complete |
| | | 03:40:02 | 03:57:02 | complete |
| | | 02:40:03 | 02:49:53 | failed (exit 1) |
| | | 01:40:02 | 01:40:03 | failed (exit 1) |
| mdc-flow-forecasts (reads gwrc-env) | 55 */3 * * * | 03:55:10 | 03:57:49 | complete |
| | | 00:55:11 | 00:58:25 | complete |
| | | 2026-12-08 21:55:10 | 21:57:48 | complete |
| | | 2026-12-08 18:55:14 | 18:59:28 | complete |
| | | 2026-12-08 15:55:12 | 15:57:53 | complete |

`docker service ls` showed no hutt-flow-forecast service on the swarm. GWRC's `env-qa` and
`tethys-web-service/env-raw` extractions are not deployed either.
