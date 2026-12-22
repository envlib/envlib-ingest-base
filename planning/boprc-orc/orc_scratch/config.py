"""A SCRATCH council config for ORC (plan step 4.2, toolkit 0.15.0 before release): local runs only (`--local`).

Not ORC's repo: its site rulings are Mike's at the council step. Here EM287 (`Discharge.Hydrotel.NIWA`) is kept and
FA959 (which shares EM587's point) is left out, only so that a build can run. Rain is an event series with a
`max_gap` of 90 min (Mike, 2026-12-21: a gap ORC marks 'EMPTY' stays missing).
"""

from envlib_ingest_base import hilltop, hilltop_council

import stations

SOURCE = 'sos'
BASE_URL = 'http://orc52north.orc.govt.nz/service'
UTC_OFFSET = '+00:00'
usable = hilltop.site_rule(excluded=('FA959',))

SERIES = {
    'flow': {'measurement': ['Discharge.Master', 'Discharge.Hydrotel.NIWA'], 'variable': 'streamflow',
             'statistic': 'mean', 'units': 'm^3/s'},
    'rain': {'measurement': 'Rainfall.Master', 'variable': 'precipitation', 'statistic': 'sum', 'units': 'mm',
             'logging': 'events', 'max_gap': '90min'},
}  # fmt: skip
MEASUREMENTS = getattr(stations, 'MEASUREMENTS', {})

CACHE_DIR = '~/data/sos-cache-scratch'
MEMBER_TOML = '~/.envlib/orc-scratch-none.toml'  # never read: --local only

DATASETS = hilltop_council.datasets(owner='orc', abbrev='ORC', council='Otago Regional Council', region='Otago',
                                    attribution='Data licenced by Otago Regional Council (CC-BY-4.0).',
                                    variables=('streamflow', 'precipitation'), quality_codes=False)  # fmt: skip
SLOTS = stations.SLOTS
HISTORY_START = getattr(stations, 'HISTORY_START', None)

UPDATE_HOURS = 6
DEEP_DAYS = 7
DEEP_UTC_HOUR = 18
LEAD_HOURS = 2
HORIZON_MARGIN_HOURS = 24
LOCK_LEASE = None
