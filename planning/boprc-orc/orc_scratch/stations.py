"""Each series' logging interval (slot), the subhourly station tables and the history start.

Generated on 2026-12-20 by `python -m envlib_ingest_base.hilltop_council stations` from assessment/assessment.json (the raw cache). SLOTS holds
every usable slot-logged series in the cache (35), in seconds (an event series, `logging: events`, takes none). A station is in a
subhourly table when it was active in the last 30 days and fits the interval. Every station starts at HISTORY_START,
the first whole UTC day of the raw cache, which is all the history these real-time datasets take.

MEASUREMENTS records, for each series that names several measurements, the name each site is fetched under
(its pin, else the first name active in the cache, else the first listing it) and the names that listed it;
the runs follow it and alarm when the listing changes.
"""

HISTORY_START = '2026-12-14T00:00'  # the first whole UTC day of the raw cache

MEASUREMENTS = {
    'flow': {
        'EM131': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM136': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM140': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM141': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM142': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM144': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM145': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM156': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM161': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM182': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM196': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM200': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM212': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM287': {'name': "Discharge.Hydrotel.NIWA", 'listed': ["Discharge.Hydrotel.NIWA"]},
        'EM289': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM294': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM295': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM375': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM376': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM462': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM469': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM481': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM495': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM525': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM564': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM567': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM759': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM837': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EM869': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EX375': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EX666': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'EY199': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'FA780': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'FJ930': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'FK317': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
        'GT232': {'name': "Discharge.Master", 'listed': ["Discharge.Master"]},
    },
}

SLOTS = {
    'flow': {
        'EM131': 300,
        'EM136': 300,
        'EM140': 300,
        'EM141': 300,
        'EM142': 300,
        'EM144': 300,
        'EM145': 300,
        'EM156': 300,
        'EM161': 300,
        'EM182': 300,
        'EM196': 300,
        'EM200': 300,
        'EM212': 300,
        'EM287': 300,
        'EM289': 300,
        'EM294': 300,
        'EM295': 300,
        'EM375': 300,
        'EM376': 300,
        'EM462': 300,
        'EM469': 300,
        'EM481': 300,
        'EM495': 300,
        'EM525': 300,
        'EM564': 300,
        'EM759': 300,
        'EM837': 300,
        'EM869': 300,
        'EX375': 300,
        'EX666': 300,
        'EY199': 300,
        'FA780': 300,
        'FJ930': 300,
        'FK317': 300,
        'GT232': 300,
    },
}
