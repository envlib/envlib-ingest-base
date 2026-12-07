"""Read-only: fetch db objects of commons datasets (by owner) and break them down."""
import sys, urllib.request, zstandard, msgspec, envlib
from booklet import utils as bu
from ebooklet import utils as eu
cat = envlib.Catalogue()
for owner in sys.argv[1:]:
    for r in sorted(cat.query(owner=owner), key=lambda r: (r.metadata['frequency_interval'], r.metadata['variable'])):
        m = r.metadata
        data = urllib.request.urlopen(urllib.request.Request(m['data_url'], headers={'User-Agent': 'envlib-check/1'}), timeout=60).read()
        man, meta, idx = eu.parse_db_payload(data)
        ml, mt, il = eu.parse_db_payload_header(data[:eu.PAYLOAD_HEADER_LEN])
        nkeys = bu.bytes_to_int(idx[bu.n_keys_pos:bu.n_keys_pos + 4])
        ioff = bu.bytes_to_int(idx[bu.index_offset_pos:bu.index_offset_pos + 6]) if len(idx) > 80 else None
        fdb = bu.bytes_to_int(idx[bu.first_data_block_pos_pos:bu.first_data_block_pos_pos + 6]) if len(idx) > 80 else None
        z = len(zstandard.ZstdCompressor(level=3).compress(data))
        print(f"{owner:5s} {m['variable'][:22]:22s} {m['frequency_interval']:6s} total {len(data):>9,} | manifest {ml:>6,} ({len(man)} groups) meta {mt:>7,} index {il:>9,} keys {nkeys:>6} idx_off {ioff} first_block {fdb} | zstd-3 {z:>8,}")
