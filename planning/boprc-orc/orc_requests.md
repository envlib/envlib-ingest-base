# Four GetObservation requests to ORC (2026-12-20 about 21:18 UTC, from the author's machine)

Made by the author before the plan; quoted here because the review must not contact the server. Offering
`Discharge.Master@EM131` (5-min flow), `Accept: application/json`, GET
`http://orc52north.orc.govt.nz/service?service=SOS&version=2.0.0&request=GetObservation&offering=...&temporalFilter=om:phenomenonTime,<a>/<b>`.

1. `a = 2026-12-20T00:00:00.000Z`, `b = 2026-12-20T01:00:00.000Z`: HTTP 200, one observation object, 13 values in
   `result.values`, the first `['2026-12-20T00:00:00.000Z', 0.644]`, the last `['2026-12-20T01:00:00.000Z', 0.644]`;
   3.8 s. So both ends are included.
2. `a = b = 2026-12-20T00:00:00Z`: one observation object in the single-measurement shape:

   ```
   {"type": "http://www.opengis.net/def/observationType/OGC-OM/2.0/OM_Measurement", "procedure": "Environmental_Monitoring",
    "observableProperty": "Discharge", "phenomenonTime": "2026-12-20T00:00:00.000Z",
    "resultTime": "2026-12-20T21:18:19.511Z", "result": {"uom": "m^3/s", "value": 0.644}}
   ```
   (`featureOfInterest` left out here; it is the same object as in the bulk shape.)
3. `a = 2026-12-20T00:02:00Z`, `b = 2026-12-20T00:13:00Z`: one observation in the bulk shape, `phenomenonTime`
   `["2026-12-20T00:05:00.000Z", "2026-12-20T00:10:00.000Z"]`, `resultTime` `2026-12-20T21:18:23.660Z`, `result`
   with `fields` and `values` (two readings).
4. `a = 2026-12-20T00:02:00Z`, `b = 2026-12-20T00:04:00Z`: `observations` is an empty list.

The bulk shape as the probe saved it (`envlib-ingest-base/planning/boprc-orc/orc-samples.json`, `first_obs_object`):
`result.fields` = `[{name: phenomenonTime, type: time, ...}, {name: Discharge, type: quantity, uom: m^3/s}]`,
`result.values` = `[[stamp, value], ...]`.
