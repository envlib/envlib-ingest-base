# HRC (Horizons Regional Council): the assessment, the gate and the go-live (2026-12-23 and 24)

**Status: live.** Five datasets on the commons since 2026-12-23 20:56 UTC, updated hourly by the stack `hrc-env-envlib` ("Live",
below), and feeding tethys since the same day (`planning/feed-hrc/README.md`). The repo is `envlib-ingest-hrc`.

Server `https://hilltopserver.horizons.govt.nz/`, `data.hts`, read from New Zealand. From the swarm it answers only
through the New Zealand exit (`planning/nz-exit/README.md`). The scripts are here. The assessment's ran in the folder that holds
their inputs and outputs, `~/data/hilltop-surveys/horizons-2026-12-23/`; the gate's and the go-live's outputs are in
`~/data/hrc-gate-2026-12-24/`.

## HRC's rain needed `Rain6` (toolkit 0.17.0)

HRC's own rain gauges serve `Rainfall` from a datasource of `DataType` `Rain6` (`SCADA Rainfall`, Incremental, mm).
Before hilltop-py 2.5.0 and toolkit 0.17.0, three places refused that type:

- **hilltop-py 2.4.1**, `utils.DataType`: the enum lacks `Rain6`. `web_service.measurement_list` drops the rows without a
  message (`except Exception: pass`), and `get_data` raises a `ValidationError`. HRC also serves `WindDirection` and
  `AirQuality`, and the enum lacks both.
- **The toolkit**, `HilltopSource.measurement`: only `SimpleTimeSeries` is accepted.
- **The toolkit's survey**, `hilltop_survey._is_continuous`: the same test.

With `Rain6` allowed in all three, on scratch copies, the toolkit fetched all 73 of HRC's CC BY gauges over 14 days with
no conflict (`rain6_check.py`). At the two gauges compared, the toolkit's total equals the raw XML's.

**The survey files in that folder were made without `Rain6`** and so show no HRC rain. The one to use was made the same day
on toolkit 0.17.0: `~/data/hilltop-surveys/horizons-2026-12-23-hilltop-py-2.5/`. It lists `Rainfall` at 87 sites, all
`Rain6`, and wind direction at 21. `census.json` holds the
datasources of the 257 flow, stage, and rain sites, read from the raw XML (`census.py`).

### hilltop-py's fixed lists drop more than `Rain6` (2026-12-23)

**Corrected the same day** by a full read of the seven live councils (`planning/hilltop-types/README.md`): the lists are
the smaller part of what was dropped, there are eleven values and not ten, and the fix is hilltop-py 2.5.0 with toolkit
0.17.0. What follows is the first look.

`DataType`, `TSType` and `Interpolation` are all closed lists, and a value outside them loses the whole datasource. The
eight councils' servers send ten values the lists lack (`council_types.py`):

- **`DataType`:** `Rain6`, `WindDirection`, `AirQuality`, `HydGauging`, `NameValuePairs`, `RLOffsetSection`,
  `RLFacecard`, `DigitalStatus`.
- **`TSType`:** `CheckQualSeries`. **`Interpolation`:** `Histogram`.

No live dataset was found to lose a series. None of the live councils' configured measurements had an unlisted value at
the sites read (only 8 at MDC, whose server is slow). `Flow`, `Stage` and `Rainfall` were also compared by name at every
surveyed site of six councils (`dropped_sites.py`). TDC's 24 `Rain6` rain sites are all inactive, and each also serves
its rain as a `SimpleTimeSeries`.

### Is `Rain6` the right series? (2026-12-23)

Yes. All checks cover 2026-12-08 to 12-22. No Hilltop documentation of the type was found, so this rests on the data.

- **It is HRC's rain record.** Every active `Rainfall` series is `Rain6`. The only `SimpleTimeSeries` rain at HRC's open
  gauges is `Rainfall [Rainfall]` at two sites, and it reads 0 mm where `Rain6` has 13 and 32 mm (`rain_series.py`).
- **The values are tip depths in mm.** The server labels the type "6.00 Minutes" but serves each tip at its own second.
  At Mangahao at Kakariki the summed tips equal the server's own hourly totals in all 337 hours. At Makino at Halcombe
  Road and Tamaki at Tamaki Reserve the 14-day totals agree.
- **It matches independent gauges** (`rain_neighbours.py`). At three gauges within 3 km of another agency's, the totals
  are 25.8 against 27.3 mm, 35.2 against 32.4, and 27.0 against 27.3. The hourly correlation is 0.88 to 0.94 and is
  highest at zero lag, so the hours line up.
- **Three gauges are dead** (`rain_months.py`): Mangaone at Milson Line (390), Mt Maire Repeater (19352) and Whangaehu at
  Tukino Repeater (2343) read 0 mm in every month from July to 2026-12-23, while their neighbours had 28 to 202 mm a month.
  Makino at Cheltenham (581) agrees with its neighbours until November, then has 11 mm in December against 40 to 72.
  Mangaetoroa at Scarrows (39), first thought faulty from two weeks of data, looks right over the six months: a
  consistently wetter gauge at 458 m.
- **`Rainfall (backup)`** (also `Rain6`) has data at 66 of the 73 gauges. It agrees with the primary within 15 % or 2 mm
  at 53 and disagrees at 13 (`rain_backup.py`); neither is always the better one.

## What the server has

Active: a reading since 2026-11-23. "HRC, open" is `RecordingAuthority1` `MWRC` with `DataLicense` `CC BY 4.0`.

| measurement | active | HRC, open | units | interval |
|---|---|---|---|---|
| `Flow` | 96 | 87 | l/s | 5 min at 92 |
| `Stage` | 168 | 147 | mm | 5 min at 139, 15 min at 20 |
| `Rainfall` (`Rain6`) | 86 | 73 | mm | each tip as an event, and an hourly zero |
| `Rainfall [Rainfall]` | 26 | 2 | mm | other agencies' gauges, mostly |

- **Site metadata is complete:** every site has a SiteID, no SiteID repeats, and only two test sites lack coordinates.
- **Clock:** fixed NZST. 23 of 24 sampled stage sites are continuous across both 2026 daylight-saving changes, and the
  other has no data then (`steps.py`).
- **Rain gaps:** over 14 days, `max_gap` 3 h leaves 18 wet hours (15.5 mm) absent across the 73 gauges; 2 h leaves 19.
- **Licence:** 5 active MWRC sites are `CC BY NC 4.0`, which the commons refuses: Manawatu at Teachers College, Mangahao
  at No. 2 Dam, Whangaehu at Tangiwai Flood Gauge (flow and stage), Mangatainoka at Pahiatua Dairy Factory, and Turoa at
  Repeater (rain).
- **Other agencies' open sites, left out of HRC's datasets** (Mike, 2026-12-23; Tapuae at Waituna West was let in on
  2026-12-24, below) and noted here for later. Seven active sites are `CC BY 4.0` but recorded by another agency. HRC's
  server is where they can be read; their owner would be the agency.

  | SiteID | site | authority | data | latitude, longitude |
  |---|---|---|---|---|
  | 9987 | Turitea at Ngahere Park | PNCC | flow, stage | -40.40871, 175.65502 |
  | 11243 | Ngahere Park Climate Station | PNCC | rain | -40.40484, 175.64874 |
  | 11360 | Tapuae at Waituna West | RDC | rain | -39.99441, 175.72316 |
  | 14041 | Whanganui at Kirikau | RDC | rain | -39.01138, 175.12178 |
  | 1264 | Ngaruroro Catchment at Ngamatea | RDC FWS | rain | -39.44647, 176.19687 |
  | 2350 | Whangamomona at Marco Road | DOC FWS | rain | -39.09779, 174.76248 |
  | 2189 | Waitangi at Tangiwai | WAWRS | flow, stage | -39.47873, 175.57590 |

  The two `FWS` gauges may be fire-weather stations that envlib already has from FENZ: the nearest are 8.4 and 13.3 km away,
  which decides nothing, because a council's copy can sit up to 20 km from the FENZ station. Every other active
  site of another agency has no licence or a non-commercial one.
- **Two pairs share a location**, so they share a `station_id`. Aohanga at Owahanga Station (20024) and Owahanga at
  Owahanga Station (17897) serve the same stage and rain, and flows that differ from about 2026-12-10. Manganui o te Ao
  at Ashworth (377) stopped on 2026-12-03, and Manganuioteao at Ashworth (21225) continues it.
- **High stage values** (`stage_levels.py`): six sites read 60 m or more. Five are dams or gates: Upper Mangahao at No.1
  Dam, Makino at Floodgates, Tutaenui at Dam E4 and at Dam W3, and Porewa at Dam 73. The sixth, Matarawa Diversion at
  No. 3 Line, reads 942 m at a site 9 m above sea level. The toolkit's default top is 55 m; ES's is 1000 m.
- **Not a river's stage: 20 sites left out of stage** (Mike, 2026-12-23), because they do not fit the datasets' envlib
  feature, `waterway`. Their rain, where they have it, stays.
  - **Lakes:** Dudding (726), Heaton (728), Herbert (17729), Kohata (17724), Koitiata (689), Papaitonga at Staff Gauge
    (11338), Pauri (745), William (14850), Wiritoa (439).
  - **Lagoons:** Omanuka (17730), Pukepuke (19363), Rakau Hamama (19718), Rakau Hamama West (19719).
  - **Dams:** Porewa at Dam 73 (19463) and at Dam 100 (1839), Tawataia Dam (19397), Tutaenui at Dam E4 (19506) and at Dam
    W3 (19505), Upper Mangahao at No.1 Dam (1994).
  - **Pump station:** Kop 4 at Pump Chamber (19552).
- **Drains and floodways stay in stage** (Mike, 2026-12-23): they are open channels.
- **The doubtful sites, settled by Mike on 2026-12-24.** He checked them, and the sites the map left out, against HRC's own
  website: a site is used when its data can be downloaded there. The sites are in `envlib-ingest-hrc/config.py`, and the map
  (`envlib-ingest-hrc/assessment/sites-proposed.geojson` and `.md`) is made from it by `site_map.py`.

  | SiteID | site | what was doubtful | ruling |
  |---|---|---|---|
  | 9958 | Whangaehu at Tangiwai Flood Gauge | marked `CC BY NC 4.0` | used, stage only |
  | 11274 | Turoa at Repeater | marked `CC BY NC 4.0` | used |
  | 581 | Makino at Cheltenham | rain very low in December only | used |
  | 14247 | Makino at Floodgates | stage 96 m | used, rain and stage |
  | 11360 | Tapuae at Waituna West | recorded by RDC, `CC BY 4.0` | used |
  | 45, 14046 | Mangahao at No. 2 Dam, Mangatainoka at Pahiatua Dairy Factory | marked `CC BY NC 4.0` | left out |
  | 19352, 2343 | Mt Maire Repeater, Whangaehu at Tukino Repeater | dead rain gauges | left out |
  | 390 | Mangaone at Milson Line | a dead rain gauge; flow and stage appear to be for low-flow conditions | left out |
  | 17897 | Owahanga at Owahanga Station | the same place as Aohanga (20024) | left out |
  | 377 | Manganui o te Ao at Ashworth | stopped 2026-12-03; 21225 continues it | left out |
  | 108 | Matarawa Diversion at No. 3 Line | stage 947 m, at about 9 m above sea level | left out |
  | 729 | Lake Horowhenua at Weir | a lake level, at a site that also serves flow | left out |
  | 14472 | `ATH-2008012389` | stage 33 m, named by a consent number | left out |
  | 16706 | HDC Stormwater at Fairfield Rd (rain, stage) | on HRC's website, but recorded by HDC under `CC BY NC 4.0` | left out; it could be added if HDC agrees |

- **Makino at Floodgates' stage looks like a height above sea level:** it reads 96 m, and Makino at Reids Line, 0.4 km away, is
  listed at an altitude of 99 m. The stage dataset's top is therefore 1000 m, ES's value, and not the toolkit's 55 m.
- **Sites used against the server's licence field:** 340, 9958 and 11274 are treated as `CC BY 4.0` by Mike's rulings, while
  HRC's server marks them `CC BY NC 4.0`. OPEN_WORK item: "Ask HRC to correct its licence markings".
- **Wind, if it is ever wanted:** `Wind Speed` and `Wind Direction` (19 sites each) have the interpolation `Histogram`, which
  the toolkit refuses. It seems to mean a value for a whole interval; no definition was found.

## The 60-day cache and the site assessment (2026-12-24)

The raw cache holds 278 series from 2026-10-24 20:15 UTC (`~/data/hilltop-cache/hilltopserver.horizons.govt.nz_data.hts/`); no
request failed. The assessment is `envlib-ingest-hrc/assessment/assessment.md`. The outputs of the scripts named here are in
`~/data/hrc-gate-2026-12-24/`. Mike approved the datasets in `config.py`, and left out the two faulty series below, on
2026-12-24. `cache_ranges.py` compares every series with the datasets' limits, and `odd_series.py` looks at the odd ones.

- **Interval:** 116 of the 123 flow and stage sites fit 5 and 10 min alike. Six more log every 15 min, and Whitebait Creek at
  Edinburgh Terrace (14254) about every 20 min; the seven stay hourly.
- **Rain:** 62 of 71 gauges log each tip; none fits 10 min. With `max_gap` 3 h, 52 of 9,697 wet hours are absent, and 49 of
  them are at one gauge (`planning/tdc-trc/max_gap_table.py`).
- **Manawatu at Te Ao Nui's rain (19353)** has a zero reading once a day, not hourly. Of its 60 days the hourly dataset would
  store 62 hours, and 42.5 of its 122.5 mm would be absent. Left out of rain.
- **Mangahao at Kakariki's flow (43)** is negative in 94 % of its readings, with a median of -90 m3/s (`odd_series.py`). Its stage
  and rain look ordinary. Left out of flow.
- **Other negative flows** are left out by the 0 floor, as at the other councils: most readings at Makino at Rata Street (575)
  and Mangaone West at Lees Road (19345), and half at Makino at Makino Farm (19355), all within 0.06 m3/s of zero; and
  Pohangina at Saddle Road Bridge (1808), about -5 m3/s until early November and positive since.
- **Single wrong readings get through any NZ-wide limit:** Linton Drain at Tane Road (10969) reads a stage of 45 or 48 m
  three times (1,358 m3/s in the flow), and Kaikokopu Stream at us Himatangi Town (19495) 45 m once. A top of 55 m would keep
  them too.
- **Makino at Floodgates** stays between 95.96 and 96.12 m. No other site passes 11 m, those wrong readings aside.
- **The cron minute, :33** (`planning/tdc-trc/arrival.py`; one hour, nine snapshots, 21:05 to 21:50 UTC on 2026-12-23): by :22,
  81 of 83 flow, 115 of 123 stage and all 70 rain series held a reading past the top of the hour, and none more arrived
  by :42.
- **Clocks:** no series is stamped ahead of the time it was asked for (the newest is 7 min behind), so there is no sign
  of a logger on daylight time; one whose data arrives an hour late would not show. No two sites kept share a location.

## The gate (2026-12-24)

A local build on toolkit 0.17.0 (`create`, first stamp 2026-12-16T20:00, then the history from the cache), against tethys's
`hrc-env` (`compare.py --gate`, `--since 2026-12-03`, because tethys stopped on 2026-12-10). **The gate's exit is FAIL, and no
failure is a fault in envlib's data** (`gate.txt`, `gate_unequal.txt`, `raw_mean_10min.txt`):

- **Rain** equals the sum of its raw readings in every hour, and no wet hour is lost. The gate's two rain failures say that no
  station joins tethys, which has never held HRC's own gauges.
- **Flow and stage, against their own raw readings** (`gate_unequal.py`, computed without the toolkit): 0 of 114,783 flow and 0
  of 173,399 stage hours differ.
- **Flow and stage, against tethys:** 1,628 of 60,674 shared hours differ, for three reasons and a remainder.
  - 1,122 are tethys's averaging. It averages the segments between readings without regard to their length, which is off
    wherever readings are unevenly spaced; its algorithm, rerun on the same raw readings, gives tethys's values.
  - 303 are Makino at Floodgates' stage: tethys holds 65.536 m too little, because its packing cannot hold 96 m. The feed
    has the same limit.
  - 126 are the last hour tethys holds, which its last run saw only in part.
  - 77 are not explained one by one. They cluster at 12:00 UTC and on tethys's last day, where its fetches began and ended.
- **The 10-min datasets** (`raw_mean_10min.py`; every fifth interval): 332,249 intervals compared, and one differs, in the
  build's first interval. Shifted by one interval, 49 % disagree.
- **The planted defects** (`gate_plants.py`): all 13 are caught on HRC's data.

## Live (2026-12-23, UTC)

Mike ran `create` and the five history backfills (`go_live.sh`, 20:50 to 20:56 UTC; first stamp 2026-12-16T20:00). Every dataset
in the commons has the local build's stations and equals it in every value, from 2026-10-25 to 2026-12-23T19:00
(`planning/wcrc/live_vs_local.py`: 114,891 flow, 174,222 stage and 100,375 rain hours, and 1,662,052 10-min values). The logs
are in `~/data/hrc-gate-2026-12-24/`.

**The cron runs on the swarm at :33 through the New Zealand exit** (the stack `hrc-env-envlib`, image 0.1). Its first run, 22:33
UTC, updated all five datasets with no failed request, and closed the hours since the create. It took 9.5 min, about 2 s per
series; TDC takes 4 to 5 min for half the series through the same exit. HRC's tethys feed runs after it, at :52. The first daily
sweep (2026-12-24 20:33 UTC) updated all five datasets in 14 min, and the feed after it was on time.

## Tethys (`hrc-env`), before the feed

GDC's seven products, stopped at 2026-12-10T02:00 UTC (`tethys_stations.py`, `tethys_compare.py`). The feed now writes four of
them and has filled the hole: `planning/feed-hrc/README.md`.

- **Flow:** 84 of 92 stations are HRC, open. **Stage:** 129 of 147.
- **Rain:** none of its 24 stations is. The extraction reads `Rainfall [Rainfall]`, so tethys has never held HRC's own
  `Rain6` gauges, and its 24 belong to HBRC, TRC, the Defence Force, and others.
