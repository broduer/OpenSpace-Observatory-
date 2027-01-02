# Served single-transit review fixture

`review_queue.json` is a served test fixture for the candidate detail page.
It is derived from the real canonical OSO-045 records in `results/longsearch.json`,
`results/single_event_pixel.json` and `results/single_event_viewer.json`:

- target: TIC 78055898 (OSO-045), star label `inconsistent_signal`
- sector: 32, event time BJD 2183.132, duration 2.256 h, depth 2,444 ppm
- light-curve and TPF event: the single transit of OSO-045 in Sector 32
- pixel check: `on_target`, amplitude 3,332.8 ppm, amplitude SNR 3.99, offset
  0.053 px, 61 / 61 in-transit cadences used
- TPF source: cache, file `tess2020324010417-s0032-0000000078055898-0200-s_tp.fits`
- TPF SHA-256: `0c762519d64508459d021b65428bfadf2ebd70edb13b8579ca8497249cdb1607`

The fixture is built with `oso.reviewqueue.build_queue` by the checked-in
generator `tests/fixtures/build_single_transit_fixture.py`:

```sh
python tests/fixtures/build_single_transit_fixture.py          # write
python tests/fixtures/build_single_transit_fixture.py --check  # verify it is current
```

Its `fixture.source_sha256` records the SHA-256 of the three canonical records
used at the fixed fixture time `2027-01-02T12:00:00Z`. `source_payload` is
`fixture:canonical_oso045_records`; `source_secondlook_sha256` is `null`
because this fixture is not built from `secondlook.json`.

The fixture has `fixture.canonical_queue: false`. It is **not** an entry in the
canonical `review_queue.json`, which has 0 single-transit candidates. The
dashboard shows a fixture banner and keeps `promoted: false`,
`planet_confirmation: false` and the "not a planet confirmation" guard on
every field. It is public archive data and contains no secrets.

The fixture is served at `/fixtures/single_transit/review_queue.json` and is
selected only with the allowlisted query parameter
`?fixture=single-transit`. No canonical payload is changed.
