# A New Zealand exit for the councils that refuse the swarm: the probe (2026-12-22)

The record of the OPEN_WORK item "HBRC: send its Hilltop requests through a New Zealand exit". HBRC's Hilltop server
accepts only New Zealand addresses; HRC's (since about 2026-12-10) and TDC's (since about 2026-12-20 21:30 UTC) answer
from New Zealand but not from the swarm. This probe tried the item's first exit, MEGA VPN, from a swarm node.

| file | what it is |
|---|---|
| `hilltop_through_proxy.py` | TDC's Hilltop requests through hilltop-py, with and without the proxy, run in TDC's production image (`envlib-ingest-tdc:0.1`). |

## How it ran

- **The exit:** Mike's MEGA VPN WireGuard config for New Zealand (generated in his MEGA account under Settings, then
  VPN; kept outside every repo). Mike found no device limit in MEGA's documentation, and nothing there on running the
  VPN from a server (2026-12-22).
- **The proxy:** a throwaway gluetun container (`qmcgaw/gluetun:latest`, digest `sha256:6de0e8b9…a468`) on uswest12,
  `VPN_SERVICE_PROVIDER=custom`, `VPN_TYPE=wireguard`, `HTTPPROXY=on`, its port bound to the node's 127.0.0.1 only.
  The tunnel lives in the container's own network namespace; the node's other traffic is unchanged.
- **Two changes to MEGA's config** for gluetun: its endpoint as an IP address (gluetun refuses a hostname:
  "WIREGUARD_ENDPOINT_IP: ParseAddr"), and the IPv4 address and route only (Docker's default network has no IPv6).
  The tunnel was healthy about 9 s after the start. Its exit address was in Auckland (ipinfo and three other
  sources).
- Removed afterwards: the container, the gluetun image, and both copies of the config.

## Results

From uswest12, each request through the proxy and directly (curl, 30 s limit):

| server | through the proxy | direct |
|---|---|---|
| HBRC (`data.hbrc.govt.nz/Envirodata/EMAR.hts`, Status) | 200, 0.7 s | 522 after 20 s |
| HRC (`hilltopserver.horizons.govt.nz/data.hts`, Status) | 200, 1.3 s | timeout |
| TDC (`envdata.tasman.govt.nz/data.hts`, SiteList) | 200, 1.0 s, 35.7 kB | timeout |
| GDC (`hilltop.gdc.govt.nz/data.hts`, SiteList; control) | 200, 1.0 s, 69 kB | (works direct) |

Through hilltop-py in TDC's production image (`hilltop_through_proxy.py`, `HilltopSource(..., proxies=...)`):

- **Through the proxy:** OK in 1.6 s. The SiteList (107 flow sites), the MeasurementList at HY Motueka at Woodstock (a
  station of TDC's envlib flow dataset; 46 measurements), and 2 days of its `Flow`: 565 readings, the newest at
  16:00 NZST (04:00 UTC), the hour before the request. (First written as NZDT. The window ended at the request's NZDT
  wall hour read by the server as NZST, so 565 = 47 h × 12 + 1; review nz-exit-plan-1, Fable. It supports TDC's
  `UTC_OFFSET` of `+12:00`.)
- **Direct (the control):** failed after 140 s: hilltop-py's retries, then "the server is probably down", as in TDC's
  production runs since 2026-12-20.

So `proxies=` reaches every request hilltop-py makes on that path, its retries included (`hilltoppy/utils.py`
`get_hilltop_xml` and `web_service` pass `**kwargs` to `requests.get`), and the toolkit passes it through
(`hilltop_council.source(config, **requests_kwargs)`, `hilltop_survey.measurement_list`). One hilltop-py function
drops them: `web_service.get_data`'s fallback `measurement_list` call (`web_service.py:335`). The toolkit never calls
it (both review arms).

## The plan and its build (2026-12-22)

The plan (draft 3, after review `nz-exit-plan-1`, Fable and Sonnet; findings, verdicts, and Mike's rulings in
`~/git/ai-review-harness/results/nz-exit-plan-1/synthesis.md`) has four steps:

1. **Toolkit 0.16.0:** `HilltopSource` reads `ENVLIB_HILLTOP_VIA` (`hilltop.VIA_ENV`, `hilltop_via`); a failure
   through it raises `ViaUnreachable`; an SOS council with it set logs a warning. Tests: `tests/test_hilltop_via.py`
   (22, about 0.6 s, one on the wire through a local proxy) and an autouse fixture in `tests/conftest.py` that unsets
   the variable. `via_mutants.py` and its log: 17 of 17 mutants killed, each by the test written for it. The suite: 825
   passed in 28.5 s before the tests, 847 in 28.4 s after, and 847 with a junk value set in the shell.
   After code review `nz-exit-code-1` (Fable and Sonnet; `~/git/ai-review-harness/results/nz-exit-code-1/synthesis.md`,
   Mike's rulings of 2026-12-23): `ViaUnreachable` says whether the exit itself answered (a TCP connection to it), the
   value is checked in a helper so no raising frame holds it (Sentry sends frame locals), IPv6 and port 0 are refused,
   and the survey's own requests are wrapped too. Tests: 32 (0.7 s), including both wrapped calls the review found
   untested, an empty window through the route, and the exit test on the wire. `via_mutants.py`: 31 of 31 killed. The
   suite: 857 passed in 28.8 s. One existing test, `test_overlap.py::test_no_request_follows_a_redirect`, fails with a
   shell `HTTP_PROXY` set: the `overlap` command uses `urllib`, and `urllib` follows that variable. The test does not
   touch the route.
2. **The exit:** repo `envlib-nz-exit` (`docker-swarm.yml`, `prepare_wg_conf.py`, README with the runbook). After the
   code review, the script writes only the five fields gluetun reads, never prints a line of the file, reads names
   case-insensitively, merges repeated `Address` lines, checks the keys, and writes through a new 0600 file renamed into
   place. Its tests (`tests/test_prepare_wg_conf.py`, 18, synthetic keys) and `wg_conf_mutants.py`: 11 of 11 killed.
3. **TDC:** image 0.2 on base 0.16.0, `ingest.py` on `hilltop_council.make_adapter`, the variable and the network in
   its stack file. The local gate, from New Zealand with toolkit 0.16.0 and the variable unset (2026-12-22 22:03 to
   22:05 NZDT, logs in `~/data/tdc-exit-2026-12-22/logs/`): `create --local` built 38, 48, 53, 38, and 42 stations
   (flow, stage, rain, 10-min flow, 10-min stage), the live datasets' counts; `update --local` merged 38, 47, 52, 38, and
   42, one stage and one rain station having nothing in the 6-hour window; no `clock:` or name alarm. Flow's min/max QC
   set 205 values outside [0, 20000] m³/s to missing in the 7 days, as TDC's config did before.
4. **After TDC's first runs:** the gap heals by itself if the first working run comes by 2026-12-27 21:30 UTC.

| file | what it is |
|---|---|
| `via_mutants.py`, `.log` | The mutation check of the route's tests. |
| `wg_conf_mutants.py`, `.log` | The mutation check of `envlib-nz-exit`'s `prepare_wg_conf.py` and its tests. |

## Not yet known

- Whether the exit stays up unattended for days, and how gluetun behaves when MEGA's server restarts or rotates.
- Whether MEGA's endpoint address changes (the config names a host; gluetun needs its address).
- What the councils see: one shared consumer VPN address for all three servers.
