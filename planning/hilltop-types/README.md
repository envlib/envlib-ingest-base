# What hilltop-py dropped, and the fix (2026-12-23)

hilltop-py 2.4.1 left out some of what the councils' servers send, without a message. hilltop-py 2.5.0 and toolkit 0.17.0
fix it. OPEN_WORK item: "hilltop-py drops every series whose type it does not list". Review round:
`hilltop-types-plan-1` (Fable 5.2 and Sonnet 5.6), then `hilltop-types-code-1` (Fable 5.2); reports in the review
harness's `results/`.

## What was lost

The raw MeasurementLists of all 2,466 sites that serve a configured measurement name at the seven live Hilltop councils,
read 2026-12-23 (`~/data/hilltop-surveys/type-lists-2026-12-23/`; `harvest.py`). On pandas 3, which every live image has:

| council | sites | measurements | lost by 2.4.1 | of these, not because of the type | lost by 2.5.0 |
|---|---|---|---|---|---|
| GDC | 120 | 5,718 | 33 | 0 | 0 |
| GWRC | 932 | 25,731 | 206 | 17 | 0 |
| TDC | 311 | 7,175 | 1,797 | 1,643 | 0 |
| TRC | 136 | 2,675 | 360 | 360 | 0 |
| ES | 207 | 11,233 | 17 | 0 | 0 |
| WCRC | 123 | 923 | 2 | 0 | 0 |
| MDC | 637 | 31,349 | 288 | 9 | 0 |
| **all** | **2,466** | **84,804** | **2,703** | **2,029** | **0** |

Three causes, all hidden by one `except Exception: pass`:

- **The type lists** (674). `DataType`, `TSType` and `Interpolation` were closed lists. The seven servers send eleven values
  outside them: `Rain6`, `WindDirection`, `AirQuality`, `HydGauging`, `NameValuePairs`, `RLOffsetSection`, `RLFacecard`,
  `DigitalStatus`, `DepthProfile`, `CheckQualSeries` and `Histogram`.
- **Units `m2` and `m3`**, which `convert_value` reads as a time of day on pandas 3, and **a fractional `Divisor`** such as
  0.001 (2,029 together). One bad measurement also cost every later one in its datasource.

**No configured measurement was lost at any live council**, so no live dataset was affected.

- **`<NoData/>`:** 22 datasources with that mark and no type are still skipped quietly. They list 167 measurements, eight
  under configured names. Six of the eight were asked for data and none returned any (`probe_names_and_nodata.py`). The
  same mark on a datasource that has a type hides nothing: 586 such measurements are returned, as before.
- **An odd date:** MDC's Spring Creek at Motor Camp lists the year 0219. On pandas 2 that emptied the site's whole list.
  Now it costs the three datasources that hold it, each with a warning.

## How the fix was checked

- **Every saved list, 2.4.1 against 2.5.0** (`strict_compare.py`; values, Python types and column types): no row lost or
  changed, no new duplicate name, nothing logged on pandas 3. Two cached rows changed, as intended: MDC's site 2403 repeats
  two names in a check series, and the standard series now wins.
- **The replay gate** (`replay.py`): the real adapters with each council's own config, 0.16.0 with 2.4.1 against 0.17.0 with
  2.5.0. All 3,162 configured rows, 3,060 hourly fetches and 3,060 daily checks are identical. It fails on each of three
  plants: a repeated `Flow`, a `CheckQualSeries` in place of the real one, and a changed column number. Its limits are in its
  docstring.
- **Mutants:** 31 of 31 caught in hilltop-py on pandas 2.3.3, and 29 on 3.0.2, where the two faults in the date check have
  no effect (`mutants_hilltoppy.py`). 15 of 15 in the toolkit (`mutants_toolkit.py`).
- **Filtered lists** (`filtered_lists.py`): the hourly run asks for one measurement's list, and the saved lists are full
  ones. At 80 pairs of site and measurement across the seven councils, the configured row was the same in both.
- **Code review** (`hilltop-types-code-1`): no change at any live council. It led to three changes: a UTC offset on a
  server's dates is accepted again, a measurement without a column number no longer breaks its site, and there are more
  tests. It also showed that the gate does not see what is asked of the server.
- **Real replies** (`sample_new_kinds.py`): 24 samples of the newly visible kinds, read before the fix was written, on a
  prototype. The only errors were the servers' own.

**Facts about the servers**
- MDC and HRC ignore the `Measurement` key of a MeasurementList request and send the whole list. GDC, GWRC,
  TDC, TRC, ES and WCRC sent lists of the full length too, at the five pairs printed for each.
- All 3,162 configured series are the only column of their datasource (`probe_items.py`).
- Quality series list no measurements of their own.

## Known limits

- A number or date that pydantic cannot read, such as `7-Oct-2013`, leaves its row out with a warning. None was seen.
- If two standard series ever share a configured name, the hourly run uses the last one listed. The daily check raises an
  alarm.
- For a name that a check series shares with a standard one, the `Hilltop` class's `get_data(tstype='Check')` uses the
  standard one's column number. The toolkit never asks for check data.
- If a council moves a configured series to a type 2.4.1 could not see, the hourly fetch used to fail and now stores the
  readings. The daily check refuses the site for its own run and raises an alarm.
- If only some of a site's dates have a UTC offset, pandas 3 cannot hold them in one column: the `Hilltop` class returns an
  empty list with a warning, and `web_service.measurement_list` raises. No server sends an offset.

`sample_new_kinds.py` and the two probes are kept as they ran, in a scratch folder with the parsed lists beside them. They
contact the councils' servers.
