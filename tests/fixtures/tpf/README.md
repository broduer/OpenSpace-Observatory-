# Real TPF test fixture

`tess2020324010417-s0032-0000000078055898-0200-s_tp.fits` is a real, unmodified
TESS SPOC 2-minute target pixel file from MAST. It is the Sector 32 target
pixel file for TIC 78055898 (OSO-045), the canonical single-transit candidate
with an `on_target` pixel verdict.

The file is stored here so `tests/test_final_round.py` can run the cached
single-transit pixel path offline. Inside the test, `pixel.http_get` is
disabled and `pixel.RAW_DIR` points at this directory. The test reads the FITS
header, checks the SHA-256 against `provenance.json` and the `.sha256` sidecar,
and checks the known `on_target` result. The sidecar follows the required
cached-TPF integrity convention: every cached TPF has a `.fits.sha256` sidecar,
and `oso.pixel.read_tpf` verifies it on every read, raising a clear checksum
error on a mismatch without downloading a replacement. If an old cached TPF has
no sidecar, the read hashes the file once, writes the sidecar and treats the
entry as verified. Sidecar writes use one shared writer with a unique temporary
name (process id plus random suffix) and an atomic rename. A crash between the
TPF rename and the sidecar rename leaves the TPF without a sidecar; the next
read re-hashes it, writes the sidecar and accepts it as verified. The
corrupt-cache test copies this file to a temporary directory, then either
truncates the FITS header or flips a byte while keeping the sidecar.

Provenance fields (target, sector, cadence, source URL, checksum) are in
`provenance.json`. The fixture is public archive data, contains no secrets,
and is not a planet confirmation.
