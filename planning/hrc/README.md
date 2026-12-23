# HRC (Horizons Regional Council): what its envlib ingest needs (assessed 2026-12-23)

Server `https://hilltopserver.horizons.govt.nz/`, `data.hts`, read from New Zealand. From the swarm it answers only
through the New Zealand exit (`planning/nz-exit/README.md`). The scripts are here; they run in the folder that holds
their inputs and outputs, `~/data/hilltop-surveys/horizons-2026-12-23/`.

## HRC is not config-only: its rain needs `Rain6`

HRC's own rain gauges serve `Rainfall` from a datasource of `DataType` `Rain6` (`SCADA Rainfall`, Incremental, mm).
Three places refuse that type:

- **hilltop-py 2.4.1**, `utils.DataType`: the enum lacks `Rain6`. `web_service.measurement_list` drops the rows without a
  message (`except Exception: pass`), and `get_data` raises a `ValidationError`. HRC also serves `WindDirection` and
  `AirQuality`, and the enum lacks both.
- **The toolkit**, `HilltopSource.measurement`: only `SimpleTimeSeries` is accepted.
- **The toolkit's survey**, `hilltop_survey._is_continuous`: the same test.

With `Rain6` allowed in all three, on scratch copies, the toolkit fetched all 73 of HRC's CC BY gauges over 14 days with
no conflict (`rain6_check.py`). At the two gauges compared, the toolkit's total equals the raw XML's.

**The survey files here were made without `Rain6`** and so show no HRC rain. The survey reuses its stored
MeasurementLists: delete `measurement-lists.json` before running it again on the fixed versions. `census.json` holds the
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
- **Some gauges look faulty** and need a look at the site review. Mangaone at Milson Line reads 0 mm where a gauge 1 km
  away has 27 mm. Mangaetoroa at Scarrows has 140 mm against 63 mm at 3.8 km, and the two do not correlate.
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
- **Two pairs share a location**, so they share a `station_id`. Aohanga at Owahanga Station (20024) and Owahanga at
  Owahanga Station (17897) serve the same stage and rain, and flows that differ from about 2026-12-10. Manganui o te Ao
  at Ashworth (377) stopped on 2026-12-03, and Manganuioteao at Ashworth (21225) continues it.
- **High stage values** (`stage_levels.py`): six sites read 60 m or more. Five are dams or gates: Upper Mangahao at No.1
  Dam, Makino at Floodgates, Tutaenui at Dam E4 and at Dam W3, and Porewa at Dam 73. The sixth, Matarawa Diversion at
  No. 3 Line, reads 942 m at a site 9 m above sea level. The toolkit's default top is 55 m; ES's is 1000 m.
- **Not a river's stage:** lakes, lagoons, dams, and one consent-numbered site (`ATH-2008012389`) are among the 147.

## Tethys (`hrc-env`)

GDC's seven products, stopped at 2026-12-10T02:00 UTC (`tethys_stations.py`, `tethys_compare.py`).

- **Flow:** 84 of 92 stations are HRC, open. **Stage:** 129 of 147.
- **Rain:** none of its 24 stations is. The extraction reads `Rainfall [Rainfall]`, so tethys has never held HRC's own
  `Rain6` gauges, and its 24 belong to HBRC, TRC, the Defence Force, and others.
- The feed's weekly window will not refill the hole that began on 2026-12-10 unless its first run is made wider.
