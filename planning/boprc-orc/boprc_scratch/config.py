"""A SCRATCH council config for BOPRC (plan step 4.3, toolkit 0.15.0 before release): local runs only (`--local`), on
uswest12 (BOPRC's server is whitelisted to the swarm's processor nodes), in a throwaway container.

Not BOPRC's repo: its site rulings are Mike's at the council step. Here every candidate label is kept, the default
first, so that the build exercises the name lists: flow `Primary`, then `Primary_TideRemoved` (FO620177) and
`Operational` (JL350292); stage `Primary`, then `Operational` and `NZVD2016` (the datum-only site). Rain is an event
series with a `max_gap` of 2 h, a placeholder until the council step chooses it from 60 days of cache.
"""

from envlib_ingest_base import hilltop, hilltop_council

import stations

SOURCE = 'sos'
BASE_URL = 'http://sos.boprc.govt.nz/service'
UTC_OFFSET = '+00:00'
usable = hilltop.site_rule()

SERIES = {
    'flow': {'measurement': ['Discharge.Primary', 'Discharge.Primary_TideRemoved', 'Discharge.Operational'],
             'variable': 'streamflow', 'statistic': 'mean', 'units': 'm^3/s'},
    'stage': {'measurement': ['Stage.Primary', 'Stage.Operational', 'Stage.NZVD2016'], 'variable': 'gage_height',
              'statistic': 'mean', 'units': 'm'},
    'rain': {'measurement': 'Precip Total.Primary', 'variable': 'precipitation', 'statistic': 'sum', 'units': 'mm',
             'logging': 'events', 'max_gap': '2h'},
}  # fmt: skip
MEASUREMENTS = getattr(stations, 'MEASUREMENTS', {})

CACHE_DIR = '/work/cache'
MEMBER_TOML = '/work/none.toml'  # never read: --local only

DATASETS = hilltop_council.datasets(owner='boprc', abbrev='BOPRC', council='Bay of Plenty Regional Council',
                                    region='Bay of Plenty',
                                    attribution='Data licenced by Bay of Plenty Regional Council (CC-BY-4.0).',
                                    quality_codes=False)  # fmt: skip
SLOTS = stations.SLOTS
HISTORY_START = getattr(stations, 'HISTORY_START', None)

UPDATE_HOURS = 6
DEEP_DAYS = 7
DEEP_UTC_HOUR = 18
LEAD_HOURS = 2
HORIZON_MARGIN_HOURS = 24
LOCK_LEASE = None
