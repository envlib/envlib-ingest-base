# Recorded Hilltop responses (test fixtures)

Responses from Gisborne District Council's public Hilltop server (`http://hilltop.gdc.govt.nz/`,
`data.hts`), recorded on 2026-11-28 and trimmed for the tests in `test_hilltop.py` and
`test_hilltop_assess.py`.

Data: Gisborne District Council, licensed under CC BY 4.0
(<https://creativecommons.org/licenses/by/4.0/>). Only sites whose SiteInfo carries
`DataLicense = CC BY 4.0` are included.

- `sitelist_water_level.xml`: the `Water Level` SiteList with site parameters, cut to two sites
  (Waipaoa River at Kanakanaia, Hikuwai River at Willowflat), with each site's Comment added.
- `measurementlist_kanakanaia.xml`: Kanakanaia's MeasurementList, cut to its `Water Level` and
  `Gauging Results` datasources (the rated `Flow` beside `Flow [Gauging Results]`).
- `getdata_kanakanaia_water_level.xml`: the first two hours of 2026-11-20 NZST (25 readings).
- `getdata_*error*.xml`, `getdata_empty_1927.xml`: the server's answers for a window past the
  record, one more than 100 years back, an unknown measurement, and an in-range window with no data.
- `wharerata_rain_stamps_2023q3.npz`: the stamps (UTC, as minutes since 2023-07-01) of Wharerata
  at Radio Track Rd's `Rainfall` (SiteID 2892, CC BY 4.0), July to September 2023: a 10-min gauge
  that lost about a quarter of its slots in August. Only the stamps are kept; the tests supply values.
- `es_hamilton_burn_rain_2026-12-09.npz`: Environment Southland's `Rainfall` at Hamilton Burn at Mt Hamilton Road
  (`http://odp.es.govt.nz/`, `data.hts`, SiteID 1307, `DataLicense` CC BY 4.0) on 2026-12-09 UTC, from the raw cache
  pulled on 2026-12-14: an event logger, with 0.5 mm tips at arbitrary seconds and a 0 every 5 min (406 readings,
  59.0 mm, code 0). Arrays `t` (int64 µs UTC), `v` (mm) and `q` (quality code). Data: Environment Southland,
  licensed under CC BY 4.0.
