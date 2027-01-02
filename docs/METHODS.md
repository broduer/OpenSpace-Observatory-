# Methods

This note describes how the OpenSpace Observatory (OSO) pipeline searches public TESS
light curves, how it labels signals, and how the code is checked. Every number shown on
the website is produced by the Python package in `oso/` from the files in `results/`.
Survey thresholds live in `oso/config.py`; classification thresholds are in
`oso/classify.py`.

## 1. Data and sample

* **Input light curves:** TESS SPOC 2-minute cadence PDCSAP light curves from the public
  MAST S3 bucket (`stpubdata`, `tess/public/tid/...`). No proprietary data are used.
* **Sectors:** the survey searches Sectors **108 and 109** (2026), giving a ~54-day
  baseline. A target must be observed in both sectors.
* **Extended baseline:** every flagged star is then looked up on MAST for **all other
  public SPOC 2-minute sectors** (sectors 1–107). In this run 473 extra light curves were
  found for 152 of the 163 flagged stars (0–6 per star; 11 have none outside Sectors
  108–109), and the stitched baselines reach up to ~8 years (2,907 days). Extra sectors
  are listed under `data/cache/ext/sectors/` and cleaned/flattened with the same code
  into `data/cache/proc/tic_{tic}_s{sector}.npz`. The original 54-day results are kept
  in `results/vetted_54d.json`.
* **Selection:**
  1. Intersect the MIT 2-minute target lists of the two sectors (5,578 stars).
  2. Drop stars with Tmag outside 7.0–11.5 and stars already listed as a TOI or
     confirmed-planet host by TIC (leaves 1,515 stars).
  3. Read each remaining star's FITS header with an HTTP Range request and keep FGK
     dwarfs with Teff 4300–6800 K, log g ≥ 3.9, radius 0.4–1.8 R☉.
  4. The sample is **every** star that passes (356 in this run); there is no
     hand-picking.
* **Processing cache:** cleaned, detrended light curves are cached as compressed
  NumPy files under `data/cache/proc/` so that re-vetting does not re-download FITS
  files. The single-transit and long-period search (§4d) reads all 1,185 cached sector
  light curves of all 356 survey stars (17,769,285 cadences: 799 sectors for the 163
  flagged stars and 386 downloaded Sector 108–109 sectors for the 193 unflagged stars)
  and needs no network access.
* **Target pixel files:** the pixel-level check in §4c uses the public SPOC 2-minute
  target pixel files (TPFs) for the 6 planet candidates (28 sector files), cached
  under `data/cache/pixel/raw/` with their original SPOC names. A cached TPF is
  read directly and never re-downloaded; the results record `tpf_source` per
  sector and a top-level `cache` block. Every cached TPF has a required SHA-256
  sidecar (`.fits.sha256`) beside it. On every read, `oso.pixel.read_tpf` hashes
  the file once and compares it with the sidecar; a mismatch raises a clear error
  and never falls back to the network. If an old cache entry has no sidecar, the
  read hashes the file once, writes the sidecar atomically from that digest and
  treats the entry as verified (backfill on read); a read-only cache with a
  missing sidecar fails clearly without writing or corrupting anything. Sidecar
  writes use one shared writer (`oso.tpf_cache.write_sidecar_digest`) with a
  unique temporary name per write (process id and random suffix), then an atomic
  rename, so two concurrent writers leave one complete sidecar and no stray temp
  files. Cache saves use one shared atomic writer (`write_cache_entry`) with an
  exclusive per-directory lock: it removes the old sidecar, renames the new
  cache file into place, then writes the sidecar. If the sidecar write fails or
  the process dies between the renames, the next normal read re-hashes the file,
  writes the missing sidecar, and accepts it as verified. Readers take a shared
  directory lock around verification and loading, so a rewrite cannot replace
  the file and sidecar between those two steps. The processed light-curve cache
  (`data/cache/proc/tic_*_s*.npz`) and every other cache use the same sidecar
  rule and shared writer: reads verify them, a missing sidecar is written once on
  read, a wrong hash raises without a network fallback, and a read-only cache
  with no sidecar fails clearly without writing. The other cache kinds are the
  catalogue files in `data/catalogs/`, the Gaia neighbour and variability
  lookups in `data/cache/gaia_neighbors/` and `data/cache/gaia_variability/`, the
  extension files and sector lists in `data/cache/ext/` and
  `data/cache/ext/sectors/`, the survey files in `data/cache/survey/` and the
  vet files in `data/cache/vet/`. Catalogue, Gaia, extension, survey and vet
  reads verify the sidecar before decoding JSON or CSV and propagate a mismatch
  instead of refetching from the network.
  `python -m oso tpf-checksums [--dir DIR] [--kind KIND] [--json]` accepts
  `tpf`, `proc`, `catalog`, `gaia_neighbors`, `gaia_variability`, `ext`,
  `ext_sectors`, `survey`, `vet` and `all`; it backfills every cache by default
  and reports checked, created, verified, missing and failed counts per cache.
  `python -m oso tpf-checksums --verify` never creates or changes a sidecar,
  fails on a missing or wrong sidecar, and skips cleanly when a cache directory
  is absent. The Node `prebuild` guard (`web/tests/check-export-claims.mjs`) runs
  `--verify` for every cache when it exists, and the GitHub workflow also runs
  `python3 -m oso tpf-checksums --verify` (stdlib only; skipped without a cache).
  On 2027-01-02 the caches were backfilled and verified: 35 TPFs, 1,185
  processed light curves, 8 catalogue files, 163 Gaia neighbour lookups, 163
  Gaia variability lookups, 163 extension files, 163 extension sector lists,
  356 survey files and 163 vet files (2,399 files checked, 1,179 sidecars
  created, 1,220 verified, 0 missing and 0 failed).
  The cache writer sweeps its own stale temp names (`<file>.<pid>.<12 hex>.tmp`)
  in the target directory at the start of each write. `python -m oso cache-clean
  [--dir DIR] [--kind KIND] [--json]` removes leftover temp files from all cache
  folders (or one chosen directory), never touches a real cache file or
  sidecar, leaves absent folders untouched, and reports removed paths in text
  and JSON. Locks use `fcntl.flock` on the cache directory on POSIX (shared
  readers, exclusive writers, no lock file). When `fcntl` is missing, Windows
  uses `msvcrt` byte-range locks on a hidden `.oso-cache.lock` file, which the
  OS releases on process death and which is not a cache entry or temp file. If
  neither module exists, exclusive creation of `.oso-cache.lock` serializes
  both readers and writers; that fallback leaves the lock file behind after a
  hard kill and needs manual removal. Shared reader locks are not available in
  the exclusive-creation fallback, and the multiprocess tests run on one local
  filesystem; a multi-host shared filesystem and real Windows are not tested
  here.
  Verification covers cache entries that match the TPF pattern (`*-s_tp.fits`);
  one older `tess2018319095959-s0005-0000000121589312-0125-s_lc.fits` light-curve
  FITS file also sits in `data/cache/pixel/raw/` and is not a TPF cache entry, so
  no sidecar check or cleanup command touches it. The single-event checks (§4d)
  add the OSO-273 Sector 108 TPF (downloaded on this
  run) and reuse the OSO-045 Sector 32 TPF from cache (35 TPF files on disk), the
  earlier OSO-050 Sector 5 file remains cached, and the multi-year blend pixel
  channel (§6) uses the Sector 108 TPF of each of the four injection stars (4
  additional files, 48–58 MB each, cached in the same ignored directory and
  recorded per star in `results/validation.json`). In this run the cache holds 35
  TPF files in total (28 planet-candidate + 2 single-event + 4 validation + 1
  earlier OSO-050 file).

## 2. Cleaning and detrending

1. Keep cadences with `QUALITY == 0` and finite flux and error; normalise flux to the
   sector median.
2. Remove positive outliers above 6 robust sigma and catastrophic dips below 20% of the
   median flux (clipping sigma is floored at `1e-4` so constant-flux curves do not clip).
3. Fit a robust Savitzky–Golay filter (0.75-day window, order 2) per sector, iteratively
   masking transit-like dips and flares. The stacked `time`, `flux` and `flux_err`
   arrays are used for all later measurements.
4. The per-sector robust scatter (`flat_scatter_ppm`) is recorded as the noise estimate.

## 3. Search

* **Box Least Squares (astropy `BoxLeastSquares`)** with the SNR objective:
  * Survey stage: periods 0.5–13 days on the primary sector, 8 durations from 0.03 to
    0.30 days, frequency factor 2, oversampling 5, local refinement of the strongest
    peaks.
  * Follow-up stage: periods 0.5–20 days on the stitched two-sector curve, 3 durations
    (0.08, 0.15, 0.27 days), frequency factor 2. The original survey peak is always
    evaluated too, and all alternate peaks (period multiples and harmonics) are
    recorded. For each alternate ephemeris, the depth and SNR shown on the candidate page
    are measured from the individual events at that period; they are not copied from the
    top peak.
* **Lomb–Scargle variability:** the 20-minute binned light curve is searched from 0.05
  days to half the baseline. A coherent peak with FAP < 1e-6, power > 0.1 and amplitude
  > 1200 ppm flags a variability-only candidate.
* **Follow-up selection:** a star is followed up when its strongest primary-sector BLS
  peak reaches SNR ≥ 7.0 or when it is a strong variability-only star (capped at the 40
  strongest). The number of targets that pass each stage is written to
  `results/summary.json`.

## 4. Follow-up vetting and extended-baseline re-check

* **Per-event depths:** each predicted transit has a local baseline fitted outside the
  event; the mean, error, odd/even split, depth scatter (reduced χ² and fractional RMS
  scatter), the number of individually detected epochs (depth ≥ 2.5σ) and per-sector
  depths are computed.
* **Secondary eclipse:** the light curve is scanned at up to 71 phases between 0.15 and
  0.85 for a second dip; the phase-0.5 depth and SNR are stored separately (`depth_half`,
  `snr_half`). The secondary box and its local out-of-transit baseline window (out to
  two durations) are kept at least 2.5 durations clear of the primary eclipse. For a box
  that is wide compared with the orbit (no valid phase remains) the scan is skipped and
  no off-phase flag is raised; phase 0.5 is still measured when it is clear of the
  primary.
* **Out-of-transit modulation:** the folded light curve is binned in phase outside the
  transit (starting just beyond the transit box). If the half-range between the highest
  and lowest out-of-transit bins exceeds 25% of the transit depth at > 5σ, a warning
  (`phase_curve_modulation`) is recorded: the folded curve varies smoothly outside
  transit (phase curve, ellipsoidal variation, pulsation or spots) rather than showing a
  flat baseline. This caps planet confidence at low.
* **Trapezoid fit:** a symmetric trapezoid plus a local linear baseline gives ingress
  fraction, flat-bottom fraction, fitted depth and duration. A fitted depth below 30% of
  the event depth means the signal is not a localised transit (`not_transit_shaped`).
* **Photocenter shift:** in-transit versus out-of-transit flux-weighted centroid in
  column and row direction (TESS pixel = 21″); a shift above 0.02 px (~0.4″) with > 4σ
  significance flags a blend.
* **Keplerian duration check:** expected circular-orbit duration from the TIC radius and
  log g; ratios above 3 or below 0.25 are a warning.
* **Gaia DR3 neighbours (40″):** queried through the VizieR mirror (`I/355/gaiadr3`,
  with ESA TAP as fallback) and cached. The target is matched by position and G
  magnitude; crowding is the neighbours' G-band flux within 21″ relative to the target;
  a neighbour within 15″ and ΔG < 2.5 is a hard blend flag. Gaia RUWE > 1.4 adds a
  warning.
* **Catalogue cross-checks:** NASA Exoplanet Archive TOI and confirmed-planet tables by
  TIC and position (25″), AAVSO VSX (30″), ASAS-SN (45″), Gaia DR3 variability classes
  and eclipsing-binary membership through VizieR (`I/358/vclassre`, `I/358/veb`), and
  the ExoFOP-TESS target page for TOI/CTOI/planet counts.
  "New" means none of these matched at run time.

### 4b. Extended-baseline re-vetting

For every flagged star with extra public SPOC 2-minute sectors:

1. The extra sectors are cleaned, flattened and stitched with Sectors 108 and 109.
2. Each 54-day candidate period — the primary, 2× primary, alternates and top follow-up
   BLS peaks, de-duplicated within 1% — is refined with a local BLS search around
   ±1.5% in frequency (or ±3/T if that is wider). The coarse grid step is 1/(5T); a fine
   pass and an ultra-fine pass follow, the last chosen so the period holds phase to
   within 5% of a transit duration across the whole baseline (capped at 161 steps). This
   precision matters: a period error that smears transits at the ends of a multi-year
   baseline would otherwise create false epoch-to-epoch depth scatter.
3. For each refined candidate the covered epochs are measured locally; a candidate is
   "detected" when at least two epochs are individually detected (depth ≥ 2.5σ) and the
   mean depth is positive. The detected candidate with the highest mean-depth
   significance (mean depth / error; ties broken by number of detections and BLS SNR)
   is chosen. Ranking on mean event depth rather than raw BLS power avoids keeping a
   period that predicts many extra epochs with no dip.
4. If no candidate is detected, the refined old-primary ephemeris is still tested when
   at least two predicted transits have data: candidates whose dips do not repeat are
   downgraded (`inconsistent_signal` or a non-planet label by the normal rules). If fewer
   than two predicted transits have data, the 54-day result is kept unchanged and the
   extension status is `not_covered`.
5. The chosen ephemeris is re-vetted with every test above on the extended light curve
   (per-event depths, odd/even, secondary scan, out-of-transit modulation, trapezoid
   shape, centroid, Keplerian duration, per-sector consistency) and re-classified with
   the same label rules. The phase-folded web export is rebuilt from the extended
   light curve.
6. Stars with no extra sectors keep their 54-day result (`no_extra_sectors`);
   stars with extra sectors but no transit-shaped candidate to refine keep their 54-day
   classification, variability or known object (`no_transit_candidate`).
7. Each record carries an `extension` block: status, extra/all sectors, 54-day vs refined
   periods, transits before and after, depth statistics, the table of candidate periods
   evaluated, and any failed sector downloads. OSO IDs are reassigned after sorting by
   label, confidence and SNR on the extended results. `results/vetted_54d.json` keeps the
   complete pre-extension records. The ±1.5% frequency restriction is deliberate, because
   it keeps the refinement fast and phase-coherent; signals that remain inconsistent are
   re-searched with the global alias and harmonic family of §4e. The same
   extended-baseline vetting and classification path is tested with known ephemerides
   injected into real multi-year light curves in §6.

### 4c. Pixel-level difference-image check (planet candidates)

`python -m oso pixel` asks whether the light-curve dimming of a planet candidate
comes from the target star, using the SPOC 2-minute target pixel files (TPFs) for
every sector in `sectors_used`. It runs after classification and does not change
labels. It is a first-pass localisation screen (one TESS pixel is about 21″,
19.4–21.1″ across these TPFs; angular offsets use each TPF's WCS pixel scale
`CDELT1`), not a point-response-function (PRF) fit and not a confirmation.

* **Cadence filter and coverage audit:** `QUALITY == 0`, finite TIME, FLUX and
  POS_CORR1/2, and positive aperture flux. The aperture is the bit-2 optimal
  aperture from the TPF `APERTURE` image. TPF SAP fluxes include spacecraft
  systematics and background changes, so each pixel is detrended locally rather
  than using the SAP column. Cadences that fail the filter are not silently
  dropped: every transit window is audited against the raw rows. `n_in_expected`
  is the number of 2-minute cadence slots in the window `|t − tc| ≤ 0.45 D`
  (`round(0.9 D / cadence)`, raised to the rows present when inclusive edges hold
  one extra cadence); `n_in_used` is the number fitted; the rest is split into
  `n_in_missing` (no finite-time row, a true data gap), `n_in_manual_exclude`
  (quality bit 8, value 128: manual exclude due to an anomaly, no pointing
  solution), `n_in_other_quality`, `n_in_no_pointing` (quality 0 but no finite
  pointing) and `n_in_invalid_flux`. The partial-coverage test and the audit use
  the same integer slot count (`in_transit_coverage = n_in_used / n_in_expected`);
  when inclusive edges hold one fewer cadence than the nominal count, the empty
  slot is counted as missing (at most one per transit; for OSO-001 nominal and
  observed counts agree at 132 per transit). Per-sector and combined totals are
  reported in `in_transit` blocks; the parts sum to `expected` for every transit,
  sector and candidate.
* **Data gaps and the rejected recovery test:** in OSO-001 Sectors 108 and 109,
  the missing rows are placeholder rows with no time or flux (quality bit 4,
  Earth point); the light curves hold the same gaps, so the loss is real and
  no cadences were recovered from them (0 of 76). The manual-exclude rows carry
  finite flux but no POS_CORR1/2. An exploratory prototype that accepted them
  and interpolated the pointing (not kept in the repository) was rejected:
  the Sector 109 amplitude became 8161 ± 2895 ppm (formal error 2875 ppm against
  287 ppm before) with a −764 ppm out-of-transit flux offset, Sector 108 gave an
  unconstrained centroid (dx 18.9 ± 149 px), other candidates degraded too, and
  the combined OSO-001 amplitude was 806 ± 822 ppm (SNR 1.0). So 0 of the 47
  manual-exclude cadences were recovered and the strict filter stays.
* **Per-transit difference image:** for a transit at time `tc` with duration `D`,
  in-transit cadences are `|t − tc| ≤ 0.45 D` and the local baseline is
  `0.65 D ≤ |t − tc| ≤ 2.0 D`, clipped at `0.5 P` and kept at least `0.65 D` from
  neighbouring transits. At least 20 in-transit and 40 out-of-transit cadences are
  required. Each pixel is modelled on the out-of-transit cadences as
  `c0 + c1 (t − tc) + c2 POS_CORR1 + c3 POS_CORR2`. The difference image is the
  mean in-transit model minus the mean observed in-transit image, divided by the
  out-of-transit aperture flux `F_ap`; the PSF template `P` is the normalized
  model image at the in-transit times.
* **PSF fit:** on the stamp without its outer 1-pixel border, the difference
  image `d` is fitted with

      d = A P + B ∂P/∂x + C ∂P/∂y + U

  `A` is the fractional dimming at the target relative to the aperture flux, `U`
  a uniform background, and `(dx, dy) = (−B/A, −C/A)` is a first-order estimate
  of the offset of the dimming source from the target in pixels. The gradient
  terms absorb a shifted PSF; for large offsets (near or above 1 px) the linear
  estimate over-shoots, so it shows the direction and flags off-target dimming
  rather than measuring a precise position.
* **Per-transit uncertainty and clipping:** a formal covariance of `(A, B, C)`
  comes from the out-of-transit residuals and the leverage of the in-transit
  mean prediction; it captures a bad local baseline at that specific transit.
  In a sector with at least four transits, a transit whose formal `σ_A` is above
  6× the sector median is dropped (if at least three remain).
* **Per-sector uncertainty:** with fewer than four usable transits, the
  covariance is measured at 400 random control epochs in the same TPF (centres
  kept at least 2.5 durations from real transits, with the same period-clipped
  window as real transits) and clipped at 4 MAD per coefficient. With four or more transits, the covariance is the
  transit-to-transit scatter of `(A, B, C)` divided by the number of transits
  (also 4-MAD clipped). The formal covariance of the mean is added to this
  empirical covariance; centroid errors are propagated from the full covariance
  by the delta method.
* **Combining sectors:** sector amplitudes and centroid components are combined
  by inverse variance. A sector whose amplitude disagrees with the other sectors
  by more than 5σ (leave-one-out) is excluded and reported; with only two sectors
  the less precise one is dropped only when its error is more than 3× the other's
  (otherwise both are kept and the error inflation below applies). When the
  remaining inputs disagree (`χ²_red > 1`), errors are inflated by `√χ²_red`
  (Birge ratio), including the centroid errors. The radial offset and its error
  use the combined `dx`, `dy`; the error treats `dx` and `dy` as uncorrelated,
  a small approximation (a few per cent for these candidates).
* **Verdict:** `inconclusive` when the amplitude SNR < 3 or the centroid is
  unconstrained; `off_target` when the offset is ≥ 1 px (about 20–21″) at ≥ 3σ;
  `on_target` otherwise; `no_data` when no sector gives a usable measurement.
  A sector is `not_covered` when no predicted transit falls inside its TPF
  coverage, and `no_data` when predicted transits have too few clean in- or
  out-of-transit cadences. Warnings: `partial_transit_coverage` (at least 25%
  of a sector's transits have < 80% of the expected in-transit cadences, or one
  transit is incomplete), `sector_shift_inconsistent` (per-sector centroid
  `χ²_red > 4`; the centroid error is inflated as above), `sector_outlier_excluded`
  and `low_pixel_snr`.

**Results (run of 2026-12-29; 28 sector TPFs for the 6 planet candidates):**

| OSO ID | Verdict | Amplitude (ppm) | Offset (px) | Offset (″) | Sectors used | Notes |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| OSO-001 | inconclusive | 658 ± 404 (1.6σ) | 0.70 ± 0.44 | 14.5 ± 9.1 | 3/3 | S108/S109 cadence coverage 51.5%/55.3%; 273/396 in-transit cadences used (68.9%; 76 gap, 47 manual exclude); shift χ²_red in y = 9.5 |
| OSO-002 | on_target | 393 ± 35 (11.3σ) | 0.15 ± 0.31 | 3.2 ± 6.3 | 4/4 | 8/31 transits partial in S107; shift χ²_red in x = 18.4 |
| OSO-003 | on_target | 229 ± 41 (5.6σ) | 0.35 ± 0.17 | 7.0 ± 3.5 | 7/7 | 11/39 transits partial in S108 |
| OSO-004 | inconclusive | 355 ± 168 (2.1σ) | 0.23 ± 0.33 | 4.6 ± 6.6 | 1/4 | S4 excluded (−37,510 ± 2,241 ppm, 16.8σ); S31/S109 not covered |
| OSO-005 | inconclusive | −141 ± 156 (−0.9σ) | 1.29 ± 0.89 | 25.7 ± 17.8 | 2/4 | S4/S31 transits in gaps; S109 30% covered |
| OSO-006 | inconclusive | 376 ± 318 (1.2σ) | 0.22 ± 0.19 | 4.4 ± 3.8 | 4/6 | S5/S109 not covered |

**OSO-001:** the three transits give per-sector amplitudes of 1756 ± 476 ppm
(Sector 5), 181 ± 270 ppm (Sector 108) and 854 ± 340 ppm (Sector 109), and a
combined 658 ± 404 ppm (SNR 1.6) with `dx = −0.33 ± 0.15 px`,
`dy = +0.62 ± 0.49 px`, offset `0.70 ± 0.44 px` (`14.5″ ± 9.1″`, 1.6σ). The
pixel amplitude agrees with the light-curve depth (724 ± 73 ppm) and the offset
is consistent with the target, so there is no evidence for an off-target blend;
but the standalone pixel-level detection is below 3σ and the verdict is
inconclusive. Each of the three transit windows holds 132 in-transit cadences
(396 total). Sector 5 uses all 132. Sector 108 uses 68, loses 55 to data gaps
(41.7%) and has 9 manual-exclude cadences; Sector 109 uses 73, loses 21 to gaps
(15.9%) and has 38 manual-exclude cadences. Overall OSO-001 uses 273 of 396
expected in-transit cadences (68.9%), loses 76 to data gaps and counts 47 as
manual exclude (quality bit 8, no pointing solution); no cadences were
recovered from the gap rows, and a test recovery of those 47 cadences failed
validation (§4c), so they stay out of the fit. The per-sector
centroid shifts disagree (reduced χ² 9.5 in y), the control-epoch error is
conservative, and Gaia DR3 lists no neighbour within 40″. A full PRF/centroid
analysis is still needed to confirm the transit is on target; OSO-001 remains a
candidate, not a discovery.

**OSO-002 and OSO-003** are detected at pixel level and their dimming centroids
agree with the target within this test's precision (0.15 ± 0.31 px and
0.35 ± 0.17 px). **OSO-004, OSO-005 and OSO-006** are inconclusive: OSO-004 has
only one usable sector after Sector 4 is excluded as a baseline outlier, and
Sectors 31 and 109 contain no predicted transit; OSO-005 loses two sectors to
transit gaps and gives a negative amplitude in the other two; OSO-006 has
four of six sectors measured and a low stacked SNR. No candidate is confirmed,
and an `on_target` verdict does not establish that a signal is planetary.

### 4d. Single-transit and long-period search

`python -m oso longsearch` looks for dips that the periodic search cannot find: a star
that dims once or twice in the archive. It reads every cached SPOC 2-minute sector of all
356 survey stars: the 163 flagged stars (799 sectors) and the 193 unflagged survey stars.
For the unflagged stars, the Sector 108 and 109 FITS files listed in `survey_targets.csv`
were downloaded and processed into the same cache (386 sectors; 1,185 total; 17,769,285
cadences, Sectors 4–109). Unflagged stars were assigned IDs `OSO-164` to `OSO-356` sorted
by TIC and have no stored ephemerides, so only common-mode, trend, centroid and shape
checks can reject their events. The search does not assume a period. `oso all` runs it
after `oso report`; it needs no network access, writes `results/longsearch.json` (copied
to `web/public/data/longsearch.json`) and does not change any periodic-search label.
Without `--force` an existing file is reused when it satisfies the request and has the
current star count and score-range method (a cached file with no validation is not reused
when validation is requested); `--limit N` restricts the run to the first N records for
debugging and writes only `results/longsearch.limitN.json` (canonical results and web copy
stay untouched); `--skip-validation` skips the injection test.

**Detrending and scan.** Each sector is detrended with a long masked Savitzky–Golay
filter: 1.8-day window, order 2, 5 passes, masking residuals below −2σ and above +4σ, and
splitting the curve at gaps longer than 0.4 days. The residual is flux / trend − 1. A box
matched filter scans 8 durations from 0.96 to 12 hours (0.04–0.50 days); each box is
compared with sidebands from 0.75 to 2 durations on both sides, and its noise is the MAD
of the depth array over valid centres. A centre is a candidate peak when the matched-filter
SNR is ≥ 3.5, the peak is a local maximum (tested every second cadence) and a box of the
same duration has positive depth in the standard 0.75-day flattened residual `resid`. Peaks
are clustered per sector by non-maximum suppression; the top 6 per sector and the overall
top 15 are kept, with at most 15 fitted per star.

**Event fit and measurements.** Every kept peak is fitted from every duration in the
0.96–12 hour grid. Each trial uses a window of ±max(1.5 × starting duration, 0.10 days)
with a trapezoid (centre shift, depth, t14, flat fraction) plus a linear baseline, using
`scipy.optimize.least_squares` with a soft-L1 loss (at most 150 function evaluations; t14
bounds 0.02–0.55 days). Every trial must pass the same coverage, wing and half-ratio cuts,
and the valid fit with the highest local-depth SNR is kept. This removes the bias where a
short-duration matched-filter peak sits near the edge of a longer dip and its narrow fit
window underestimates the duration. The local depth uses the fitted t14 with
in-transit ±0.45 t14 and out-of-transit wings from 0.65 to 2.0 t14, and requires at least
60% of the expected in-transit cadences, at least 10 cadences in each wing and a left/right
half-depth ratio ≥ 0.25. The same local measurement is made on the standard `resid` curve.
The single-event centroid compares the in-transit mean of `cent1`/`cent2` with the
out-of-transit local baseline; its significance combines both axes. Events enter the
reported list at local depth SNR ≥ 7 (1,233 events in this run, on 200 stars).

**Classification (first match wins).** These classifications are separate from the 163
star labels:

1. `existing_signal` – the event time is within tolerance of primary or secondary phase of
   a stored ephemeris: the main signal, the refined extension ephemeris, every extension
   candidate and every BLS peak (candidate alternates have no independent t0 and are not
   separate ephemerides). Tolerance is
   max(1.2 × t14, 0.5 × max(ephemeris duration, t14) + 0.01, 0.06) days. 1,024 of the 1,233
   events match, on 146 stars.
2. `common_mode_suspect` – shallow events (depth < 2%) with SNR ≥ 5 on non-known stars form
   a coincidence pool; an event is flagged when at least 3 distinct stars in the same sector
   dim within ±0.5 days. 119 events are flagged (the larger sector pool from the 193 unflagged
   stars raises the background coincidence count; these events are not candidates).
3. `trend_suspect` – no positive dip of matching duration in the standard 0.75-day residual,
   or a residual that is too weak. For t14 > 0.27 days the residual needs SNR ≥ 2.0 and
   ratio ≥ 0.15; for shorter events it needs SNR ≥ 0.5. 27 events fail this test.
4. `blend_or_off_target` – single-event centroid significance > 4σ and offset > 0.02 pixel
   (≈ 0.4″). 1 event ends in this class because existing-ephemeris matches take priority;
   22 events that match an existing ephemeris also carry a hard `centroid_off_target`
   flag and stay `existing_signal`. A significance > 4σ with a smaller offset is kept as a
   `centroid_high_sigma` warning.
5. `known_star_dip` – the star label is `known_object` (58 events).
6. `eclipsing_or_variable_dip` – the star label is `eclipsing_binary_candidate`, or the
   event is deep (≥ 2%), V-shaped with depth > 0.3% (ingress fraction > 0.38), asymmetric
   (half ratio < 0.5) or longer than 0.45 days (2 events: one existing label and OSO-168
   in Sector 108, a 5.7% deep dip, which is an unflagged star with only sector 108–109 data).
7. `single_transit_candidate` – everything else (2 events). `planet_like` further requires
   depth ≤ 2%, half ratio ≥ 0.6, 0.03 ≤ t14 ≤ 0.42 days, ingress ≤ 0.38 (or depth ≤ 0.3%)
   and implied radius ≤ 2.5 R♃ if the dip is on the target.

**Result: two single-transit candidates (OSO-273 and OSO-045).**

- **OSO-273** (TIC 143205487, new ID `OSO-273`, star label `unflagged_survey`), Sector 108,
  BJD 4291.136, 2.28 hours, local depth 1,740 ± 134 ppm, SNR 13.02. It was found only after
  the 193 unflagged survey stars were downloaded and searched (its star has Sector 108 and
  109 light curves and no stored ephemerides). The standard 0.75-day residual confirms it
  (1,718 ppm, ratio 0.99, 12.75σ), the half ratio is 0.71, the ingress fraction is 0.21,
  the light-curve centroid offset is 0.0078 px (13.2σ; flag `centroid_high_sigma` because
  the offset is below the 0.02 px hard cut but the significance is above 4σ), and the
  implied radius is 0.68 R♃ (7.64 R⊕) if on target. Its Sector 108–109 multi-sector check
  finds no clean matching dip in Sector 109 because Sector 109 does not cover this event
  time. **The single-event pixel check is `off_target`**: the difference image places the
  dimming source 3.69 ± 0.36 px (10.2σ; 74.6″) from the target, with amplitude
  3,100 ± 328 ppm (9.5σ) and 61 of 62 in-transit cadences used. The light-curve centroid
  alone did not flag a hard blend because the offset was small; the pixel difference image
  reveals an off-target source. OSO-273 is therefore the top-ranked search candidate
  (score 55.1, range 52.6–57.6) but is a likely blend and must not get radial-velocity time
  until imaging resolves the off-target source.
- **OSO-045** (TIC 78055898, star label `inconsistent_signal`), Sector 32, BJD 2183.132,
  2.26 hours, local depth 2,444 ± 348 ppm, SNR 7.01. The standard 0.75-day residual
  confirms it (2,590 ± 356 ppm, ratio 1.06, 7.28σ), the half ratio is 0.94, the ingress
  fraction is 0.49 (warning `v_shaped_mild`; at 0.24% depth it is below the 0.3% hard
  V-shape cut), the centroid offset is 0.0006 px (1.0σ), `n_coincident` = 1, and no
  existing ephemeris predicts it. With R = 1.143 R☉ the implied radius is 0.55 R♃
  (6.16 R⊕) if the dip is on the target. The star is also resolved as coherent
  4.0194-day variability in §4e; its stored 12.9936-day ephemeris is not supported and no
  stored ephemeris predicts this dip. It is rank #3 (score 46.0, range 44.4–50.0), a
  marginal candidate (SNR 7.01), not a planet.

**OSO-050 is no longer a single-transit candidate.** With the 3.5σ matched-filter scan and
multi-duration fit, the Sector 5 event of OSO-050 (TIC 682491) refines to 4.96 hours,
1,088 ppm, SNR 26.3. Its `n_coincident` is 3: the ±0.5-day pool contains OSO-050,
OSO-008 at BJD 1443.81 and a 6.1σ refined residual dip on OSO-025 at BJD 1444.07. It is
therefore classified `common_mode_suspect` and excluded from single-transit candidates.

**Pixel-level check of both single-transit candidates.** `python -m oso pixel-event` reuses
the difference-image code and TPF cache of §4c at each single event epoch (period fixed to
one epoch; 400 random control epochs at least 2.5 durations clear of the event set the
uncertainty instead of transit-to-transit scatter). The check was run with `--force` for
OSO-273 (TIC 143205487, Sector 108, BJD 4291.136, 2.28 h; one TPF downloaded on this run)
and OSO-045 (TIC 78055898, Sector 32, BJD 2183.132, 2.26 h; TPF from cache). Results:

- **OSO-273: `off_target`.** Fitted pixel amplitude 3,100 ± 328 ppm (SNR 9.45; formal
error from the sector file 283 ppm, control-epoch error 328 ppm; 400 controls), centroid offset 3.69 ± 0.36 px
= 74.6″ ± 7.3″ (10.2σ), aperture depth 3,100 ppm; 61 of 62 expected in-transit cadences
used (1 data-gap cadence missing). On the 20.36″ pixel scale this source is clearly off
the target star. The single-epoch TPF is a localisation screen, but a 10σ offset at
3.7 px is strong evidence that this single dip is a blend or a neighbouring variable,
not a planet on OSO-273.
- **OSO-045: `on_target`.** Fitted pixel amplitude 3,333 ± 835 ppm (SNR 3.99; formal
out-of-transit error 355 ppm; 400 controls), centroid offset 0.053 ± 0.082 px
= 1.08″ ± 1.67″ (0.65σ), aperture depth 3,580 ppm. All 61 expected in-transit cadences
are used (100%), with no gaps or excluded cadences. This is the only one of the two
single-transit candidates with an on-target pixel result.

The check is exported to `results/single_event_pixel.json` (and the web copy), shown on
the dashboard and `/methods`, and shown with the follow-up plan in the interactive event
viewer. It is a first-pass localisation screen and does not confirm a planet.

**Long-period pairing.** Clean events are those with SNR ≥ 7, a passing residual check, no
common-mode flag, no hard centroid rejection and no existing-ephemeris match. Events matched
to an existing ephemeris are never paired, because any long period built from them would be
an alias of the known signal. On each star, up to 8 events (5 for known objects) are paired
if Δt ≥ 20 days, the duration ratio is ≤ 1.8 and the depths agree within max(3σ, 35%). Every
alias P = Δt/n ≥ 20 days is tested: for each contiguous segment of detrended data, every
predicted epoch inside the segment (excluding the two defining events) is measured with the
same local box depth. A covered epoch is consistent when its depth SNR is ≥ 2 and its depth
lies between 0.33 × the pair mean − 2σ and 2.5 × the pair mean + 3σ, with σ the larger of the
epoch error and the pair error. One inconsistent covered epoch makes the alias `refuted`; at
least one consistent epoch with none missing makes it `supported`; otherwise it is
`pair_only`. Up to 3 supported periods per star are kept (deduplicated within 1%), or else
one canonical `pair_only` period with up to 12 alias periods. Pair classifications are
`existing_signal_long_period`, `known_star_long_period_pair`,
`eclipsing_or_variable_long_period` and `long_period_candidate`. In this run two pairs
pass the duration and depth cuts, both on known objects: OSO-118 (Δt = 30.91 d,
P = 30.92 d, pair-only; no covered extra epochs) and OSO-122 (Δt = 308.12 d,
P = 30.812 d, supported by one extra consistent epoch at BJD 4045.186 in Sector 98:
600 ± 145 ppm, SNR 4.15). Both are classified `known_star_long_period_pair`.
**No new long-period candidate is found.**

**Multi-sector combining and candidate ranking.** Every star is searched in all its cached
sectors. For each single-transit candidate the `multi_sector` block records the sectors
searched for that star, any dip in another sector that matches its depth and duration
(using the same duration-ratio ≤ 1.8 and depth-agreement cuts as pairing), whether any
other sector covers the event time, and a plain false-alarm statement. Matches are sorted
into three groups: clean unmatched dips count as independent support; dips already matched
to an existing ephemeris are reported separately and are not independent support; and
flagged or trend-vetoed matches are also reported separately and are not counted.
Combining is not a free reduction of the false-alarm rate: a one-off dip is not expected
to repeat, so a missing dip in another sector does not lower the false-alarm rate when
that sector does not cover the event time. A clean matching dip in k other independent
sectors lowers the chance roughly from p to p^(k+1), assuming the sectors are independent.
In this run OSO-045 was searched in sectors 5, 6, 32, 107, 108 and 109. No clean unmatched
matching dip appears in the other 5 sectors; the similar Sector 5 dip is already matched to
an existing ephemeris, is not independent support, and none of the other 5 sectors covers
BJD 2183.132, so its false-alarm rate stays at the single-sector value. OSO-273 (Sector 108)
was searched in sectors 108 and 109. Sector 109 has no clean matching dip and does not cover
BJD 4291.136, so its false-alarm rate stays at the single-sector value. No expected sector
is missing for any of the four candidates; the payload still records `missing_sectors: []`
and `n_missing_sectors: 0`, and the code reports a missing expected sector as
`single_sector_missing_data` rather than counting it as no support.
Long-period pairs record the sectors of both defining events plus any consistent extra
epochs; OSO-122 has two consistent sectors (98 and 109) and OSO-118 has two (106 and 107).
OSO-122's extra epoch at BJD 4045.186 in Sector 98 is weak: 600 ± 145 ppm (SNR 4.15)
versus 1397 ppm mean depth for the defining dips (43% of the mean). The pair multi-sector
text therefore says this epoch gives only partial support and is not independent sector
confirmation. The multi-sector check sees only the events kept per star by the search (up
to 15 strongest peaks); a faint matching dip in another sector could be dropped before the
check. The four candidate stars in this run have 8 (OSO-273), 8 (OSO-045), 5 (OSO-122) and
10 (OSO-118) reported events. A duplicate row for the same event is skipped by sector and
rounded mid-time, so one event cannot be counted twice even if its duration differs.
Every single-transit and long-period candidate is ranked by a transparent 0–100
explain-away score. Single-transit scores use local SNR, residual consistency, an
on-target centroid, planet-like shape, residual veto and multi-sector matches; pair scores
use status, extra epochs, misses and shape. The score never uses the candidate label or
the later pixel-event check. A weak extra epoch (SNR below 5 or depth below half the pair
mean) earns 3 points instead of 10. Each score has a per-candidate range computed by
re-running the score with plus or minus one sigma measurement uncertainty: for single
transits, local SNR and standard-residual SNR each move by ±1; for pairs, extra-epoch depth
and SNR each move by ±1σ (depth ± depth_err, SNR ±1), changing a strong epoch (10 points)
to weak (3 points) only when the shifted value crosses the strong threshold. Flags, centroid
status, multi-sector counts and the candidate label stay fixed. The range is a ranking aid,
not a probability. In this run the order is #1 OSO-273 (score 55.1, range 52.6–57.6;
unflagged star with an SNR 13.0 dip and residual confirmation, but `centroid_high_sigma` and
a later pixel check that is `off_target`), #2 OSO-122 (score 48.0, range 48.0–55.0; two
clean dips and one weak extra epoch, known-object label, 10 alias periods; trial P 30.812 d
with dip gap 308.12 d), #3 OSO-045 (score 46.0, range 44.4–50.0; unmatched SNR 7.01 dip
with residual and centroid agreement but a mild V-shape, local SNR near the cut, and no
multi-sector confirmation) and #4 OSO-118 (score 25.0, range 25.0–25.0; pair-only on a
known object). The dashboard shows the rank, the point score with its range beside it, the
reason each candidate survives, its main risk, its rank factors, its single-event pixel
verdict and its multi-sector check next to every candidate. Ranked single-transit candidates
link to `/events/[id]`, an interactive viewer with the light curve around the event (dip
band and mid-time marked, hover readout, detrending and zoom toggles, with a robust local
linear baseline from the out-of-transit wings removed so the dip is visible against
stellar variability), the pixel-centroid result and a follow-up plan. The plan puts the pixel-centroid check first and radial
velocity second; for OSO-273 the off-target pixel result sets pixel priority low and puts RV
on hold until imaging resolves the blend, while OSO-045 has both priorities high. The OSO-045
pixel check remains the stronger follow-up path despite its lower search rank. The viewer
data are exported by `python -m oso eventviewer` to `results/single_event_viewer.json` and
`web/public/data/single_event_viewer.json`.

**Data integrity pass.** Three risks were checked. (1) An injected test signal must be
found and classified by the pipeline: the `strong_injection_probe` injects a 5000 ppm,
4.08 h dip at every valid position in a validation sector with no existing   ephemeris (Sector 106, TIC 139638029). The first pinned validation sector (Sector 107,
TIC 100656225) was skipped because its star has a 0.687 d ephemeris whose aliases cover
those epochs, so the probe used Sector 106, TIC 139638029. The probe runs scan, multi-duration
refinement, the SNR ≥ 7 cut, the background check, existing-ephemeris matching, residual
and centroid flags and classification; this run found 3/3, all classified
`single_transit_candidate` with `resid_ok` true. Weak injections are still incomplete and
are reported separately in the recovery table. (2) A filtering bug must not be able to
zero the background count: in addition to the detected-and-excluded `n_background` count,
`n_background_sites` counts pre-existing strong dips at the true injected time and
duration before any detection or refinement cut and independent of the peak scan. This
run counted 15, 14, 13 and 11 sites at 300, 600, 1200 and 2400 ppm (53 total), and the
unit tests force the peak filter to return no peaks and check that the site count stays
non-zero. The site count still uses the same detrending, local-depth aperture and
background-consistency thresholds, so it is scan-filter-independent, not independent of
every filter. A `background_gate_probe` also adds a pre-existing 5000 ppm dip to the real
baseline (Sector 106, TIC 139638029) and requires the gate to flag it while leaving the clean
baseline unflagged; it passed. (3) A stored score must match a fresh recompute for every
candidate, not just one: the test recomputes `_rank_candidates` from deep copies of all
single-transit and long-period candidates and compares the stored ranking, and the payload
write guard recomputes it before every write. It checks that every candidate appears once,
that score, range, rank, reason, main risk and fingerprint match, and that each candidate's
evidence fingerprint matches. The fingerprint is a SHA-256 of **every** candidate field
except the derived ranking fields (rank, score, score range, reason, main risk, factors
and the fingerprint itself), so new evidence fields are covered automatically. (4) A
multi-sector check must not count one event twice and must report a missing sector as
missing, not as no support: matching skips duplicate rows with the same sector and
rounded mid-time (even if the duration differs). Expected sectors come from
`sectors_expected` when present; otherwise they are `sectors_used` plus
`extension.extra_sectors_expected` for flagged stars (the 193 unflagged stars carry
`sectors_expected = [108, 109]`). Expected sectors with no searched light curve are listed
in `missing_sectors` with `n_missing_sectors`, and a single-transit candidate with no
match and a missing sector gets `multi_sector_support = single_sector_missing_data` and an
explicit sentence that the missing sector is reported as missing and not counted as no
support. The canonical cache has every expected sector, so real candidates carry
`missing_sectors: []`; the caller helper and dedupe are covered by tests on synthetic
rows. (5) A payload write must not drop a candidate or change its evidence: before every
write, `run_longsearch` takes a snapshot of the candidate set, evidence fingerprints,
events, counts and ranking from the search result, and `_verify_payload_integrity`
refuses a dropped or duplicated candidate in either list, a changed score, range or
evidence field, a wrong fingerprint, a changed events/counts/ranking block, or internal
counts that do not match the candidate and event lists. `_write_payload` writes to a
temporary file and renames it. Tests drop the last candidate from both candidate lists
and ranking with counts adjusted, and change fields that the old hand-picked fingerprint
missed (`resid_depth_ppm`, `implied_radius_rjup`, `n_other_clean_events`), events and
counts; every case is rejected and the existing file is unchanged. (6) A
browser test must repeat the phone-width ranking check every run instead of a manual
check: `npm run test:phone` (Node + Playwright, run in `.github/workflows/browser-test.yml`
on every push and pull request) opens `/` at 390×844, checks every ranking row is visible
and inside the viewport, compares each displayed point score and score range with
`longsearch.json`, and checks that the page and ranking panel do not scroll sideways.
(6) The selected sensitivity config must really drive the search: `_normalise_search_config`
checks the window, aperture, pool and detection cuts, `run_longsearch` runs the
sensitivity pass before the star scan and passes the selected config into `_search_star`,
`_load_star_segments` and pairing, and a regression test runs the same cached star with
the baseline config, a 2.4-day window and `in_frac` 0.35 and checks that the events
change; a mocked accepted `window_2.4` result is checked to become the active config
stored in `settings.search_config` and `validation.search_config_used`. (7) Every shared payload must match the dashboard copy, including across a hard kill:
each shared payload is written into a versioned pair folder
(`results/.payload_pairs/<name>/<version>/results/<name>` and `.../web/<name>` plus
`pair.json` with the previous version, SHA-256 and bytes). The canonical path
`results/<name>` and dashboard path `web/public/data/<name>` are stable relative
symlinks through the single `.payload_pairs/<name>/current` pointer. Both files are
written and fsynced in the new version folder first, then the one `current` symlink is
switched with one atomic `os.replace`, so a crash at any point leaves either the old
pair or the new pair visible, never a mixed pair. `legacy-*` versions migrate existing
regular files (adopting equal bytes without a duplicate copy, or keeping the old
canonical bytes as the previous version when new bytes are written), and
`rollback_pair` switches the pointer back to the previous complete version. Prune keeps
only the new and previous versions (at most 2). Tests simulate a hard kill (`KeyboardInterrupt`) between the two copy writes
and at the pointer switch, check both visible copies stay on the old pair and verify
still passes, test rollback to the previous pair, legacy migration, mismatch detection
and `sync_pair` repair, invalid JSON refusal and the longsearch payload writer. The
canonical shared payloads in this repository are committed as pair symlinks plus their
`.payload_pairs` folders. `web/next.config.ts` sets `turbopack.root` to the repository
root so the Next.js build can follow the dashboard symlinks to `results/.payload_pairs`; without that setting Turbopack rejects the target as outside the project root. This was checked by a local production build; a non-Turbopack Next.js configuration is untested.
(8) An interrupted write must not leave a half-written payload that loads: payloads are
serialized and parsed before touching a file, copies are written to temporary files
inside the new version folder, fsynced and renamed there; temp files are never in the
visible results/web directories. A normal exception removes the incomplete version
folder; a hard kill can leave an orphan version folder and temp file, but the current
pointer is untouched and the next complete write prunes the orphan. Tests check the old
pair still loads and no visible `.tmp` files remain after kills at both points.
(9) A candidate with an off-target pixel check must never show as a planet confirmation:
the viewer payload sets `planet_confirmation: false` and `confirmation_status` to
`off_target_not_a_planet_confirmation` (otherwise `not_a_planet_confirmation`), the
follow-up plan carries the same flag, status and note, and OSO-273 (off target) shows
"off target", the low pixel priority and the radial-velocity hold text with an explicit
"not a planet confirmation" note in the viewer and dashboard. (10) Each candidate now
has a sector-by-sector `coverage_map` inside `multi_sector`: one row per expected sector
with `sector`, `present`, `missing`, `short`, `short_reason`, `n_cadences`, `span_days`,
`start_btjd`, `end_btjd`, `max_gap_days`, `cadence_fraction` and `span_fraction`; the
dashboard derives a `covered`/`short`/`missing` chip from those fields. A sector is
`short` when it has fewer than 60% of a normal sector's cadences (19,680 at 2-minute
cadence) or covers less than 75% of a 27.4-day sector span; `short_sectors`,
`n_short_sectors` and the existing `missing_sectors` summarize it. OSO-045's Sectors 108
and 109 are short (Sector 108 was partial in the earlier pixel check); all candidates
have no missing expected sector. The dashboard ranking rows show one chip per sector.
(11) A browser test must repeat both viewer pages every run: `npm run test:viewer`
(Node + Playwright, also in `.github/workflows/browser-test.yml`) opens the OSO-273 and
OSO-045 viewer pages at desktop width, hovers the chart and checks the readout follows
the pointer, clicks the curve-type toggle (Long detrended / Standard residual), the zoom
buttons (Close / Medium / Full window), the 2-minute-points toggle and the
compare-other-detrending overlay toggle, checks the pixel verdict and
priority text, checks the follow-up confirmation note, and fails on any page error or
any positive planet-confirmation phrase. `npm run test:phone` also checks every ranking
row's coverage map and chips at 390×844, the off-target "not a planet confirmation"
text and that the page does not scroll sideways.

The payload `passed` flag still covers only probes (1) and (2). What could not be tested:
the strong-injection probe uses one real sector, one duration and one depth, and does not
exercise long-period pairing, multi-sector matching, candidate ranking or payload export;
the background probes use one real sector and one injected dip; real stellar variability
can add background events not covered by the probes; `n_background_sites` still depends
on detrending, the local-depth aperture and the background-consistency thresholds;
multi-sector matching sees only up to 15 kept peaks per star; duplicate-row,
missing-sector and expected-sector-helper tests are synthetic because the canonical
results contain no duplicate event and no missing expected sector; the write guard checks
one process; pair writes are tested with a simulated hard kill between copies and at
the pointer switch, but not with a real power loss or disk failure, and the guard cannot
detect a candidate that was already missing before the snapshot was taken (upstream
search data loss); the phone test covers the ranking panel and coverage chips at
390×844, not every page or screen size; the viewer browser test covers desktop
Chromium only, not other browsers or phone widths; the coverage threshold (60% cadence
fraction or 75% span) is a reporting rule and does not change whether a sector is used in
the search; the pinned lower-threshold validation covers 10 pinned sectors and its injection grid; the widened extended validation covers 18 real cached sectors (10 pinned plus 8 drawn at random with a fixed seed and recorded for redraw), 4 positions, 6 durations, 5 depths, every pinned variant (including rejected variants) and a noisy-tier stress pass, and the new hazards and untested cases of this round are listed in the next section.

**Widened extended validation and guarded review queue (this round).** The extended grid now uses 18 real cached sectors: 10 pinned plus 8 random sectors drawn with fixed seed 20270102 from the 1185-row cached population, recorded with full population, excluded keys, drawn keys and SHA-256 so `redraw_random_keys` reproduces the same rows. It covers 4 positions, 6 durations, 5 depths and all 6 configurations (baseline, accepted `det_6.75` and the four rejected variants), 2160 injections per config, plus a noisy-tier stress pass on 6 noisy sectors at 6 positions and 3 shallow depths (648 injections per config). Selected `det_6.75` recovery is 1/10/58/131/231 at 150, 300, 600, 1200, 2400 ppm (baseline 1/9/55/128/229; `det_6.75` passed the extended grid (gain 7: background did not rise and recovery improved at 300, 600, 1200 ppm)); background coincidences baseline 10/12/18/18/17, selected 10/12/18/18/17. No rejected variant passes the extended grid; all four rejected variants (`pool_3.0`, `pool_2.75`, `pool_3.0_det_6.5`, `pool_2.75_det_6.0`) stay rejected. A new guarded review queue (`review_queue.json`, schema 1) exports every new dip with its common-mode map and a pixel verdict block that always says "not a planet confirmation" and sets `promoted: false` and `planet_confirmation: false`; `/review` and `/review/[key]` display it. Canonical queue: 10 entries (all 10 new dips), 0 single-transit candidates, 10 entries with a matched common-mode map, 0 map mismatches, 2 excluded maps kept in `unmatched_maps`, 0 pixel checks run (10 not applicable), 0 planet confirmations.

**Wider extended validation, guarded review queue, rollback, changes, history alert and data integrity pass (this round).** Risks, fixes and untested cases:

* **Hard-kill pair consistency.** Risk: a kill between writing the canonical and dashboard copies can leave a mismatched pair, so one page shows a new number and another page shows an old one. Fix: both copies are written into a versioned pair folder, `pair.json` records the previous version, SHA-256 and bytes, and the canonical and dashboard paths are relative symlinks through one `current` pointer that is switched with a single atomic `os.replace`. `rollback_pair` returns to the previous complete pair; `legacy-*` migration preserves existing regular-file payloads; `verify_shared_payloads` checks bytes, symlink targets and that both visible copies match the current version folder; a dangling visible symlink (deleted pair folder or broken `current`) is a failure, not skipped. `sync_pair` compares and writes exact bytes, so CRLF CSV payloads keep their line endings. Tests simulate a hard kill between the two copy writes and at the pointer switch, check the old pair is still visible and passes verify, test rollback, legacy adoption and migration, mismatch detection/repair, dangling symlinks, CRLF preservation through `sync_pair`, invalid JSON refusal and the longsearch payload writer. Untested: a real power loss or disk/filesystem failure; filesystems where symlink rename is not atomic or where symlinks are restricted (for example a default Windows checkout without symlink permission; GitHub and Linux/macOS checkouts keep symlinks); two writers racing on the same payload; a crash during the one-time legacy migration before both links are installed (the old regular files remain); and rollback only reaches the immediately previous version, which pruning then keeps at most two versions. Readers that already opened a file keep reading the old version after a pointer switch, which is the intended snapshot behavior.
* **Cross-star common-mode maps.** Risk: a common-mode flag with only a count hides whether nearby dips are shared systematics, chance alignments or a real shared signal. Fix: the second-look payload has a top-level `common_mode_maps` list with 12 maps: the 10 new lower-threshold dips (pool: all refined events from the unflagged lower-threshold scan, depth under 2%, local SNR at least 5, non-known stars, within ±0.5 days, one row per nearest event of each distinct star) and the 2 excluded similar dips (pool: canonical reported events, same rules). Every map records sector, mid-time, depth, SNR, window, minimum-star rule, pool name, every mapped star with offset hours, depth, SNR and origin, and `matches_n_coincident`. In this run all 12 maps match: new dips OSO-288 15/15, OSO-219 16/16, OSO-233 3/3, OSO-187 16/16, OSO-330 9/9, OSO-197 6/6, OSO-234 10/10, OSO-344 8/8, OSO-217 6/6 and OSO-251 8/8 stars; excluded similar dips OSO-273 20/20 (Sector 108, BJD 4305.057, 1,708 ppm, 3.31 h, SNR 18.54) and OSO-045 10/10 (Sector 108, BJD 4296.536, 3,159 ppm, 3.91 h, SNR 5.21). The dashboard renders each map as a dot strip versus time offset from the target dip plus a star table. Untested: a count match does not prove a physical common source (it could be chance alignment or a real shared astrophysical signal); the two pools differ (refined unflagged events versus canonical reported events), so star lists for new and excluded dips are not directly comparable; maps cover only one sector within ±0.5 days and only events kept by the searches (at most 15 peaks per star); no map uses pixel-level positions.
* **Widened extended grid with rejected variants and noisy-tier stress.** Risk: `det_6.75` had passed only on 10 pinned sectors, three positions and the selected/baseline pair, so the accepted cut could fail at other noise levels, durations, shallow depths or for a rejected variant that might actually pass a wider grid. Fix: `extended_validation` now tests the baseline and all 6 configurations (the accepted `det_6.75` plus all four rejected variants) on 18 real cached sectors (10 pinned plus 8 random sectors drawn with fixed seed 20270102), 4 positions (0.2, 0.4, 0.6, 0.8), 6 durations (1.92, 2.88, 4.08, 6.0, 7.92 and 12.0 h), 5 depths (150, 300, 600, 1200 and 2400 ppm) and 2160 injections per config, plus a noisy-tier stress pass over all 6 noisy sectors at 6 positions (0.1, 0.26, 0.42, 0.58, 0.74, 0.9), 6 durations and depths 150/300/600 ppm (648 injections per config; 2808 per config, 16848 total). A variant passes only if it passes both the pinned grid (which alone selects the variant) and the extended grid; an extended error or rejection makes the scan diagnostic only (`diagnostic_only_extended_validation_failed`) and never promoted. Result: baseline recovery at 150, 300, 600, 1200, 2400 ppm is 1/9/55/128/229 of 432 per depth, selected recovery is 1/10/58/131/231 (`det_6.75` passed the extended grid (gain 7: background did not rise and recovery improved at 300, 600, 1200 ppm)), and background coincidences are baseline 10/12/18/18/17 vs selected 10/12/18/18/17, background sites 90/90/90/87/80 vs 90/90/90/87/80. Selected recovery by noise tier at 300/600/1200/2400 ppm: quiet 10/144/54/144/96/144/124/144; medium 0/144/4/144/35/144/103/144; noisy 0/144/0/144/0/144/4/144. By duration selected is 61/360 68/360 77/360 79/360 81/360 65/360 (baseline recovered 60 67 74 79 78 64) at 1.92/2.88/4.08/6.0/7.92/12.0 h. Noisy-tier stress at 150/300/600 ppm: selected recovered 0/0/0 (background 7/7/7) vs baseline 0/0/0 (background 7/7/7). No rejected variant passes the extended grid; all four rejected variants (`pool_3.0`, `pool_2.75`, `pool_3.0_det_6.5`, `pool_2.75_det_6.0`) stay rejected. All 10 new dips remain common-mode suspects, with 0 new single-transit candidates and 0 new long-period pairs. Untested: the 18 sectors are cached sectors (the 8 random sectors are drawn from the cached population, not an independent sky sample); only 4 sampled positions per duration and sector and box injections with the same detrending, so other transit shapes are not covered; the noisy stress pass covers 6 noisy sectors and only shallow depths 150/300/600 ppm; recovery remains low at 150 ppm and in the noisy tier; the rejected-variant outcome is reported, not used to reselect.
* **Random-sector draw is written to the run record for exact reproduction.** Risk: a seeded draw that is not recorded cannot be audited or reproduced from the run record. Fix: `extended_validation.grid.sector_draw` records the seed, algorithm, requested count, full eligible cached population (1185 rows with sector, TIC, noise and source), its SHA-256, excluded keys, drawn keys and drawn rows (8 keys); `changes.build_snapshot` copies the full draw (population, drawn rows, keys, seed, SHA-256) into every run-history snapshot as `extended_sector_draw`. `extended.redraw_random_keys(record)` recomputes the same key list from the recorded seed, population, exclusion set and requested count alone. Tests check the live grid draw, redraw from the history snapshot and the canonical snapshot against the secondlook draw. Untested: reproducibility covers the draw list, not whether the cached population is complete or unbiased; the redraw is a shuffled order over sorted valid cached sector-target rows, not a random draw over all sky sectors.
* **Guarded review page and review queue export for new dips.** Risk: a new lower-threshold dip could be displayed or exported as a planet confirmation, or a pixel verdict could be dropped. Fix: `oso/reviewqueue.py` writes `review_queue.json` (schema 1) into the same versioned pair layout and copies it to the dashboard; `oso secondlook` syncs it and `oso reviewqueue --csv results/review_queue.csv` rebuilds JSON and CSV. Each entry sets `promoted: false`, `planet_confirmation: false`, `confirmation_status: "not_a_planet_confirmation"`, `follow_up_status: "review_queue_only_not_promoted"`, `guard: "not a planet confirmation"` and a pixel-check block with only allowed verdicts (`on_target`, `off_target`, `no_data`, `not_checked`, `inconclusive`, `not_applicable`), its own `planet_confirmation: false` and guard note; unknown raw verdicts become `inconclusive`; IDs and keys must match a safe pattern or fall back; confirmation claims in notes/labels/classification/flags/map summary/pool/star IDs are removed or replaced, non-numeric numeric fields are dropped, and only whitelisted typed pixel-check and map fields are exported. The browser sanitizer `web/lib/reviewQueue.ts` applies the same whitelist to served JSON. `/review` lists queued dips with pixel verdict, guard and matched common-mode map; `/review/[key]` shows the pixel verdict, guard, classification, map and linked pixel summary. Source secondlook SHA-256 is recorded. Canonical queue: 10 entries (all 10 new dips), 0 single-transit candidates, 10 entries with a matched common-mode map, 0 map mismatches, 2 excluded maps kept in `unmatched_maps`, 0 pixel checks run (10 not applicable), 0 planet confirmations. Tests run a synthetic single-transit candidate with `on_target`, hostile and malformed rows through `_attach_new_event_pixel_checks` -> `build_queue` -> JSON/CSV and the CLI; payload tests validate the queue schema; the phone test checks `/review`, the served real OSO-045 fixture candidate detail without a mocked route, and the synthetic route-mocked fallback plus hostile payload sanitizing. Untested: no canonical new single-transit candidate exists, so the canonical queue has no pixel-checked dip and no canonical `/review/[key]` detail entry; the first-pass pixel check itself is exercised offline with a real TESS SPOC TPF fixture as well as the synthetic fallback; client-side sanitizing runs on served JSON on top of server-side sanitizing; the claim filter is phrase-based and cannot catch every possible wording (the shared Python/TypeScript matcher now clears claim notes such as "We confirm a planet" and "No doubt: this is a planet confirmation", and export sanitizing drops claim-bearing timestamps, IDs and pixel statuses). CSV exports now prefix formula-leading cells (see the data integrity pass bullet below); the cached-TPF end-to-end test described below runs the real pixel check on both a real TESS SPOC TPF fixture and a synthetic on-disk FITS file through this guard path; the browser candidate detail is covered by the served real OSO-045 fixture without a route mock, while the synthetic route-mock remains the fallback and hostile-payload test.
* **`oso changes`, `oso rollback`, history snapshots and the dashboard history alert.** Risk: reruns silently change rankings, counts or payload bytes with no visible comparison; a rollback could move the pointer while leaving history out of step; a payload edited outside the CLI could show without a snapshot. Fix: `oso/changes.py` appends a snapshot after every CLI command that passes `verify_shared_payloads`, only when content changed (ranking, numeric scalar counts prefixed `longsearch.`, `secondlook.`, `review_queue.`, `pixel_check.` and `single_event_pixel.`, SHA-256/bytes/schema version of every shared payload except `run_history.json`, and the full random-sector draw), keeping the last 20 runs. `oso changes` prints each shared payload's SHA-256 (`sha256=`), size and schema and what changed since the last snapshot (`--json` for JSON, `--record` verifies shared payload pairs then records a snapshot if needed). `oso rollback <payload>` refuses unknown names, `run_history.json`, a missing previous pair and history out of step; it moves the canonical and dashboard pair together through `activate_pair_version`, records a history snapshot so pointer and history stay in step, verifies sync, and restores the old pair and history on failure. History consistency compares the newest snapshot's payload hashes and sizes with the visible payloads and the current pair versions. `web/app/changes/page.tsx` compares the two newest snapshots: ranking added/removed/moved/rescored, count changes with before/after/delta, payload hash changes with byte changes, both short and full hashes, first-run and no-difference states. The root layout is `force-dynamic`; `getHistoryAlert()` compares shared payload hashes with the newest history snapshot and renders a `history-alert` (`role="alert"`) naming changed payloads when a hash changed without a snapshot. Pure `comparePayloadHashes` is tested by `npm run test:payloads`; Python tests cover `changes --json/--record`, history alert, rollback success, refusals, failure restore and post-check failure, and canonical history sync. The canonical history has 5 snapshots (2027-01-02T05:09:01Z, 2027-01-02T05:18:48Z, 2027-01-02T05:19:36Z, 2027-01-02T07:01:45Z, 2027-01-02T07:02:55Z); the latest snapshot (2027-01-02T07:02:55Z) changed: `review_queue.json` hash changed, `secondlook.json` hash changed. Run-history snapshots store the full random-sector draw (population, drawn rows, keys, seed and SHA-256). Untested: the dashboard alert was not browser-tested against real drift, only by the pure function, Python history checks and the phone test asserting no alert in the canonical state; `/changes` and `/review` are now dynamic (the root layout uses `force-dynamic`), so the earlier statement that `/changes` was prerendered at build time is replaced; hashes are cached by mtime/size in the dashboard and `run_history.json` is read on each call; rollback is exercised on temporary pair layouts and canonical history is checked read-only, not rolled back; a hard kill between a rollback pointer switch and its history snapshot is not simulated (the dashboard history alert flags the drift and `oso changes --record` verifies pairs then repairs the snapshot); concurrent CLI writers are not locked; nested validation metrics are not diffed unless they are top-level numeric counts; runs that change only unshared cache files and hand edits without `--record` are not recorded; history is capped at 20 runs.
* **Older payloads must load or fail clearly, never show a wrong number.** Risk: an old or malformed payload could render missing fields as zero or a stale verdict. Fix: `web/lib/payloadVersion.ts` defines per-payload schema rules (minimum and current version, root shape, required keys and key types); a payload with no `schema_version` is legacy v1. `secondlook.json` requires v3 (widened extended validation with `sector_draw`, `rejected_variants`, noisy stress and pixel guards); `review_queue.json` requires v1 (`guard_text`, `counts`, `entries`, matching map and pixel guard); `single_event_viewer.json` accepts v1 and v2 and is regenerated at v2; other shared payloads accept v1 and check their required fields. `web/lib/data.ts` validates every payload, returns no data on failure, records the error, and the root layout shows a `payload-error-banner` (`role="alert"`) naming each failed file and how to regenerate it. `npm run test:payloads` and the CI workflow run `web/tests/payload-version.mjs`, which checks all current payloads pass, legacy viewer and longsearch payloads load, an old secondlook v1 fails with the missing field list, a future schema version fails, wrong types/shapes and malformed JSON fail clearly, a complete v3 secondlook and v1 review queue pass, and `comparePayloadHashes` flags a changed payload with no snapshot and passes when history matches canonical payloads. Untested: the error banner was exercised by unit/asset checks and the phone test checks that the banner is absent on `/changes`, not by a browser run against a deliberately corrupt payload; only top-level keys and shapes are validated, not nested value types; unknown payload names bypass the registry; old payloads are not auto-migrated (they must be regenerated); Python generators other than secondlook, reviewqueue and eventviewer still write legacy v1 payloads without `schema_version`, which the dashboard accepts.
* **Cached TPF single-transit candidate path and on-disk end-to-end pixel test.** Risk: the single-transit pixel path (`pixel.check_single_event` -> `secondlook._attach_new_event_pixel_checks` -> review queue -> exports) was only exercised with a stubbed checker because no new canonical single-transit candidate exists, so failing to reuse a cached TPF, or `tpf_source`/`tpf_file` being dropped during queue sanitization, could go unnoticed. Fix: `tests/test_final_round.py` writes a real SPOC-like TPF FITS file into a temporary cache directory under the expected Sector 1/TIC 42 filename, disables `pixel.http_get`, and runs the real difference-image pixel check through `_attach_new_event_pixel_checks(validated=True)` into the guarded queue, JSON/CSV and export scanner. `_attach_new_event_pixel_checks` records `tpf_source: "cache"` and `tpf_file` in `pixel_check`, and the Python and TypeScript review-queue whitelists preserve both fields. The test checks the on-target verdict, recovered depth, zero confirmation flags, cached source, filename, JSON/CSV content and zero confirmation claims. This synthetic 80-control test stays as the fallback. Untested for this synthetic fallback: its FITS file is not real TESS data, it uses 80 controls for speed and one sector/star; a corrupt cached TPF reports an error and does not fall back to downloading. The real TPF test and served browser fixture below close the real-file and candidate-detail gaps.
* **Guarded review triage state, notes and exports.** Risk: a reviewer status, note or export could overwrite a pixel verdict, add a promotion or confirmation flag, be changed by injected state fields, or carry a confirmation claim. Fix: `oso/triage.py` and `web/lib/triage.ts` define statuses `unreviewed`, `follow_up`, `needs_data`, `not_a_candidate`; state stores only `status`, `note` and `updated_at` per safe queue key. Unknown statuses are rejected (non-zero CLI exit; no browser state change), notes are trimmed, capped at 1,000 characters and cleared when blank or when they carry a confirmation claim; `sanitize_state` runs on load and drops `pixel_verdict`, `pixel_check`, `promoted`, `planet_confirmation` and unknown keys. Export rebuilds each row from the queue's `pixel_verdict`/`pixel_status`, forces `promoted: false`, `planet_confirmation: false`, `pixel_planet_confirmation: false` and `confirmation_status: "not_a_planet_confirmation"`, keeps guard text and `counts.n_planet_confirmations: 0`; JSON and CSV exports use the same guard. The browser stores triage in one versioned `localStorage` key and writes no shared payload; the CLI `oso triage` keeps an optional state file and exports JSON/CSV. Tests cover every status, a cleared note, a claim note cleared, hostile state injection, CLI status/note/clear/export and browser status switching, save, reload persistence, clear, JSON/CSV download and pixel verdict stability. Untested: triage is local only (browser `localStorage` is per browser/profile and the CLI state file is separate; no server sync, accounts, audit history or concurrent-writer lock); the claim filter is phrase-based; only the last update time is kept, not who changed it; an export reflects the queue loaded by the page, so a later queue update is not merged.
* **CI integrity checks (draw reproduction, pointer/history sync, export claim scan).** Risk: a changed random draw, pair drift, history drift or a confirmation claim in an export could pass CI unnoticed. Fix: stdlib-only `oso/integrity.py` (`python3 -m oso.integrity`, `oso integrity`) checks: (1) `extended_validation.grid.sector_draw` reproduces from its recorded seed, population, exclusions and requested count, and matches the latest run-history `extended_sector_draw`; (2) every shared payload pair has identical bytes, valid relative symlinks and a matching current version, and the newest history snapshot hash/byte count matches the visible payloads with no later payload change; (3) every manifest entry matches its file and bundle hash; (4) JSON exports (review queue and triage in results and dashboard copies) carry no positive confirmation text or truthy confirmation/promotion flags, and CSV exports have no positive claim in data rows and no formula-leading cell. `web/tests/check-export-claims.mjs` runs the same export scan from Node as `prebuild` and `npm run test:integrity`, so `npm run build` fails on a bad export; the GitHub workflow runs `python3 -m oso.integrity` and `npm run test:integrity` before the build. Tests cover tampered draw keys, seed and history, web-only pair drift, stale history after a payload change, manifest tamper and missing file, positive JSON/CSV claims, truthy flags, formula cells and the Node scanner exit code. Untested: GitHub Actions itself was not run from this sandbox (checked by file content and local commands); the scanners are phrase/pattern based and cannot prove the absence of every paraphrase; both use shared Python/TypeScript rules, reject non-allowlisted `confirmation_status` values, truthy confirmation/promotion alias flags such as `is_confirmed`, `confirmed` and `planet_confirmed`, and root-string claims; they scan review queue and triage export files in the results and dashboard directories, not arbitrary files; CSV formula checks cover leading `=`, `+`, `-`, `@`, tab, CR and LF after optional spaces, not every spreadsheet dialect; pointer/history checks do not lock concurrent writers; the draw check verifies the recorded list and population, not whether the sampled sectors are representative.
* **Provenance manifest with one bundle hash on the dashboard.** Risk: no single value identified the full results bundle, and a missing payload could silently produce a smaller manifest. Fix: `oso/manifest.py` hashes the 16 shared payloads (`SHARED_PAYLOAD_NAMES`, including `run_history.json`, excluding `manifest.json` itself and pair metadata), sorts by name and computes `bundle_sha256` over `name\0sha256\0bytes\n`; it writes identical `results/manifest.json` and `web/public/data/manifest.json` with per-file hashes and bytes, file count and total bytes. `build_manifest`/`write_manifest` raise a clear `ValueError` naming every missing file; `verify_manifest` checks both copies, enforces the full shared 16-file set, rejects duplicate or malformed rows, and checks per-file hashes and bytes, file count and recomputed bundle hash; the dashboard `manifest.json` payload rule validates row shapes before rendering. Shared pair writes refresh the sidecar when a manifest exists, and `oso manifest --write` rebuilds it. The dashboard `/changes` shows the bundle hash, match status, file count and bytes plus per-file rows (`provenance-manifest`), and every page footer links the full bundle hash; `web/lib/data.ts` recomputes the bundle hash in the browser from visible payloads and reports issues. Canonical manifest: 16 files, 14,241,411 bytes, bundle `43ee5b85fa34b7740c2d975bc9092a8a4fa5b6d5bd5790fe28b331fc27c5b4cf`. Tests cover a changed payload hash, missing-file messages, stale sidecar detection, canonical verification, payload schema checks and browser `/changes`/footer match. Untested: the manifest covers the shared payloads only, not raw cache files, docs or source; it is an unsigned SHA-256 hash (integrity, not authenticity); the sidecar is written to results then web rather than through one atomic pair switch, so a crash between copies is detected by `oso integrity` but needs `oso manifest --write` to repair; including `run_history.json` changes the bundle hash after each recorded run; the browser hashes visible payloads in the main thread and could be slow on much larger payloads; canonical payload bytes were not changed this round.
* **Data integrity pass (triage vs pixel verdict, manifest sensitivity, CSV formula safety).** Risk: triage could alter a pixel verdict, the manifest hash could miss a change or accept a missing file, or a spreadsheet CSV export could execute a formula. Fix: triage state sanitizes to status/note/time and export copies the queue pixel-check block; the manifest hash recomputes from all shared payload bytes and missing files fail with their names; `reviewqueue.csv_safe` and `triage.csv_safe` prefix any cell that starts with `=`, `+`, `-`, `@`, tab, CR or LF (after optional leading spaces) with a single quote in both Python and TypeScript, including numeric-like cells, and CSV scanners reject unprefixed formula cells. `tests/test_final_round.py` and `web/tests/payload-version.mjs` check all three and the phone test checks browser status, note, export and pixel-verdict stability. Untested: formula protection only changes exported CSV cells (a spreadsheet can still interpret numeric-looking text as numbers, and the leading quote is visible in raw CSV); prefixing can turn an intended negative number into text; browser triage state is local to one browser profile; manifest hashing reads whole files into memory.
* **Real TESS SPOC TPF fixture, served single-transit review fixture and unmocked browser detail (this round).** Risks, fixes and untested cases:

* **Real TESS SPOC TPF fixture for the cached single-transit path.** Risk: the cached `pixel.check_single_event` path was proven only with a synthetic 80-control FITS file, so a real SPOC product with real quality flags, pointing columns, aperture mask and PSF could fail or give a different cached-path result. Fix: `tests/fixtures/tpf/tess2020324010417-s0032-0000000078055898-0200-s_tp.fits` is the unmodified real TESS SPOC 2-minute target pixel file for TIC 78055898 (OSO-045), Sector 32, camera 3, CCD 1, 18,730 cadences, 11×11 stamp, 45,889,920 bytes, SHA-256 `0c762519d64508459d021b65428bfadf2ebd70edb13b8579ca8497249cdb1607`. `tests/fixtures/tpf/provenance.json` records the target, sector, cadence (120 s), source URL (`https://stpubdata.s3.us-east-1.amazonaws.com/tess/public/tid/s0032/0000/0000/7805/5898/tess2020324010417-s0032-0000000078055898-0200-s_tp.fits`), checksum, bytes, fetch date and an HTTP HEAD check (200, Content-Length 45,889,920, ETag MD5 `86311c77926679b3d8b958bb38f0afc5`). `tests/test_final_round.py::TestCachedTpfSingleTransitPath::test_real_spoc_tpf_cached_single_transit_path_offline` reads the FITS header, verifies the SHA-256, points `pixel.RAW_DIR` at the fixture, disables `pixel.http_get` with an exception (no network), and runs the real `pixel.check_single_event` (default 400 controls, fixed RNG seed `20261229 + 97*tic + 13*sector`) through `_attach_new_event_pixel_checks`, `reviewqueue.build_queue`, guarded triage JSON/CSV and the export-claim scanner. Observed result: verdict `on_target`, status `ok`, amplitude 3,332.8 ppm, amplitude SNR 3.99, offset 0.053 px, 61/61 in-transit cadences in the canonical record, `tpf_source: cache`, `tpf_file` preserved, zero confirmation flags; runtime is about one second. The synthetic 80-control FITS test remains the fallback. Untested: one target, one sector and one event; the fixture is a public 2021 SPOC file copied from the local cache and checked again only with an HTTP HEAD request, not re-downloaded byte-for-byte; the test does not run the full survey pipeline. Cached TPF integrity is covered separately: new downloads write the TPF and its `<filename>.sha256` sidecar as one cache write (`_write_cached_tpf`, with the new TPF removed if sidecar replacement fails), `pixel.read_tpf` checks that sidecar when it exists (older cached files without a sidecar stay readable), and `tests/test_final_round.py::TestCachedTpfSingleTransitPath::test_corrupt_cached_tpf_fails_safely_without_network_verdict_or_flag` tests a truncated FITS header and a byte-flipped file with a valid sidecar. Both fail with a clear error (`corrupt or truncated FITS header` or `checksum mismatch`), set `tpf_source: error`, make no network call, leave `single_event_pixel.json` unchanged or absent, and add no confirmation flag and no verdict field on the raw pixel check (the guarded queue renders the error as `not_checked` with the error text).
* **Served real single-transit fixture and browser candidate detail without a mocked route.** Risk: candidate detail, pixel check and triage JSON/CSV downloads were tested only with a route-mocked synthetic entry, so a served file, query routing or real OSO-045 TPF fields could break in the browser. Fix: `web/public/fixtures/single_transit/review_queue.json` is a clearly labeled served fixture (`fixture.canonical_queue: false`, provenance in `web/public/fixtures/single_transit/PROVENANCE.md`) built by the checked-in `tests/fixtures/build_single_transit_fixture.py` from real canonical OSO-045 records (`longsearch.json`, `single_event_pixel.json`, `single_event_viewer.json`); it records those three source hashes, sets `source_secondlook_sha256: null` and is checked for freshness by `tests/test_final_round.py`. It has one real target (TIC 78055898, Sector 32, BJD 2183.132), `on_target` pixel check, amplitude 3,332.8 ppm, offset 0.053 px, `tpf_source: cache` and real TPF file. The dashboard selects it only with the allowlisted `?fixture=single-transit` parameter (`resolveReviewQueueFixture` in `web/lib/reviewQueue.ts`); any other value is ignored so the canonical queue loads, and it never fetches an arbitrary URL. A fixture banner says it is not part of the canonical review queue. Triage JSON/CSV exports now also carry `pixel_tpf_source`, `pixel_tpf_file`, `pixel_amplitude_ppm`, `pixel_amplitude_err_ppm`, `pixel_amplitude_snr`, `pixel_offset_px`, `pixel_offset_err_px` and `pixel_offset_snr`; claim-bearing TPF strings are dropped, and the Python and Node export-claim scanners include served fixtures. The phone browser test at 390×844 opens `/review?fixture=single-transit` with no `page.route` mock, asserts that no request goes to `/data/review_queue.json` and that the fixture JSON is requested, clicks through to `/review/OSO-045-32-2183.132?fixture=single-transit`, checks the `on target` verdict, amplitude, offset, 61/61 cadences, TPF source and file, false promotion/confirmation flags, guard text, JSON and CSV downloads, formula safety and no overflow. The old synthetic route-mock remains as the fallback and hostile-payload sanitizer test. The same 390×844 browser test now covers fixture failure paths: an unknown `?fixture=` value is ignored and the canonical queue loads on both `/review` and `/review/[key]` (no fixture request, no fixture banner, no error), a missing fixture entry shows the not-found banner and keeps the fixture banner and guard without a crash, and a mocked corrupt-TPF queue entry shows a plain `Pixel check unavailable` error in a `not_checked` error state, with no localization verdict. Untested: the served fixture is not a canonical queue entry; only Chromium mobile emulation is tested; the fixture is static and must be regenerated if canonical OSO-045 records change; the corrupt-TPF page state uses a route mock because the served fixture is healthy; the query parameter is public on the dashboard and must keep its fixture banner.
* **Canonical review queue caveat (plain statement).** The canonical `review_queue.json` still has **0 single-transit candidates** (all 10 entries are common-mode suspects with pixel verdict `not_applicable`). The canonical survey has two ranked single-transit candidates with real cached TPFs: OSO-045 (Sector 32, `on_target`; the source for the real TPF test and the labeled served fixture) and OSO-273 (Sector 108, `off_target`). The served fixture is derived real data, not a new detection and not a queue entry. Evidence needed to remove this caveat: a real new lower-threshold dip in `secondlook.json` that passes validation and is classified `single_transit_candidate`, so `review_queue.json` contains it and the canonical detail page can be tested without a fixture. Do not remove the caveat by adding a synthetic queue entry or by changing a pixel verdict.

* **Checksum-verified cached TPFs and OTSIS Actions startup diagnosis (this round).** Risk: old cached TPFs had no `.sha256` sidecar, so a changed cached file could be read silently, and CI on the private OTSIS repo never started. Fix: the sidecar is now required on every read (`verify_tpf_checksum`); a missing sidecar is hashed once, written atomically and accepted, a wrong hash fails without network fallback, and a read-only cache with no sidecar fails clearly without writing. `backfill_tpf_checksums` and `oso tpf-checksums` backfill and verify all cached TPFs; all 35 existing TPFs were backfilled (35 created, 0 failed). Tests cover a missing sidecar getting one and passing, a wrong sidecar failing without network, a read-only cache staying unchanged, and one hash read per file during backfill. On GitHub Actions, the cause is an owner account billing lock, not a repository or workflow defect: OTSIS runs end in `startup_failure` with 0 jobs while the same workflow creates a job on the public OpenSpace mirror, whose check-run annotation says "The job was not started because your account is locked due to a billing issue." Actions is enabled for OTSIS (`allowed_actions: all`), the owner has admin, and the Pro plan includes Actions minutes (January usage shows 6 Linux minutes fully discounted, net $0). The workflow now sets `permissions: contents: read`; the owner `broduer` must clear the lock in GitHub Settings → Billing and plans (payment method and any overdue invoice), as noted in README.md. Untested: CI on OTSIS cannot start until the owner clears the billing lock; no workflow edit can bypass an account-level lock; the existing cached TPFs were backfilled without re-downloading source copies for byte comparison.

* **Concurrent TPF sidecar writes, build cache guard and footer Back to top link (this round).** Risk: two processes writing the same `.fits.sha256` could race on a fixed `.tmp` name or leave a partial sidecar; a broken cached TPF could pass the build unnoticed; and long dashboard pages needed a quick way back to the main content on a phone. Fix: `oso/tpf_cache.py` is a stdlib-only module with one sidecar writer (`write_sidecar_digest`) shared by `_write_cached_tpf`, `backfill_tpf_checksums` and `read_tpf`; every write uses a unique temporary name containing the process id and a random suffix, writes the full sidecar, then renames it atomically and cleans up in `finally`. `python -m oso tpf-checksums --verify` (and `oso tpf-checksums --verify`) verifies every cached TPF sidecar without creating or changing files, fails on a missing or wrong sidecar, and skips cleanly with exit 0 when the cache directory is absent; the stdlib-only dispatch keeps `python3 -m oso tpf-checksums --verify` working in CI without scientific packages. `web/tests/check-export-claims.mjs` (the Node `prebuild` and `npm run test:integrity` script) runs the cache check when the cache exists, so a bad cache stops `npm run build`; the GitHub workflow adds a `python3 -m oso tpf-checksums --verify` step that skips without a cache. Tests cover two concurrent writers leaving one valid sidecar and no temp files, the shared writer used by download and backfill, `--verify` passing on a good cache and failing on a wrong hash and a missing sidecar (and not creating one), clean skip of an absent cache, and the Node guard failing on missing and wrong sidecars. User-facing improvement: `web/components/SiteFooter.tsx` now has a `Back to top ↑` link to the main content on every page, checked in the phone browser test. Untested: no forced crash between the TPF rename and its sidecar rename was simulated; concurrent writers are tested with two threads in one process, while the pid plus random temp name also separates processes; the OTSIS Actions workflow still cannot start until the owner clears the account billing lock.

* **Crash-window recovery, multi-process cache writes and processed light-curve checksums (this round).** Risk: concurrent cache writes could leave a mixed TPF and sidecar or stray temp files, a crash between the two renames could leave a half state that is accepted as verified, and the processed light-curve cache had no checksums. Fix: `oso/tpf_cache.py::write_cache_entry` is the one atomic cache writer used by `pixel._write_cached_tpf` and `tess._save_proc_cache`: it writes an exclusively created unique temp file inside an exclusive per-directory `fcntl` lock, removes the old sidecar, renames the cache file into place, then writes the sidecar through the shared `write_sidecar_digest`. A sidecar failure leaves the cache file with no sidecar, so the next read re-hashes and backfills it instead of hitting a stale hash. `pixel.read_tpf`, `tess._load_proc_cache` and `longsearch._load_sector` take a shared directory lock around sidecar verification and file loading, so a concurrent rewrite cannot swap the pair between those steps. `tess._load_proc_cache` and `longsearch._load_sector` verify the `.npz.sha256` sidecar before reading; a wrong hash raises `ValueError`, a checksum-valid but unreadable `.npz` raises a clear `ValueError` instead of returning `None`, and `get_tic_lightcurves` reports either error without downloading a replacement. `python -m oso tpf-checksums` verifies both caches by default (or one with `--kind`/`--dir`), and the Node prebuild guard and CI workflow run it for both caches; the Node guard caps its failure list to five errors plus a remainder count. Tests use a ready/go file barrier so 6 real processes start writing one TPF and sidecar together and check one valid TPF, one valid sidecar, no temp files and clear results, then run 2 writers with different TPF payloads plus 2 readers together and check every read succeeds and the final TPF and sidecar match; inject a sidecar-writer failure after the TPF rename (new file and overwrite) and check that `--verify` rejects the missing sidecar while a normal read recovers by re-hashing and backfilling; cover the processed light-curve save/read/backfill/wrong-hash/read-only/unreadable/crash paths, the combined command, and the prebuild guard failing on a bad light-curve cache. The existing 35-entry TPF cache and 1,185-entry light-curve cache both verify with 0 missing and 0 failed. Untested: a real hard process kill during a sidecar temp write can still leave a `.tmp` file (never accepted as a sidecar); concurrent writes are stress-tested on one local filesystem, not a multi-host or network filesystem, and the Windows path has no `fcntl` lock; the OTSIS Actions workflow still cannot start until the owner clears the account billing lock.

**Browser tests must save a screenshot on failure so a phone-width break is visible in CI.** Risk: a failed CI browser job hides the broken layout. Fix: `web/tests/helpers.mjs` provides `withFailureScreenshot` and `captureFailureScreenshot`, which save a failure screenshot (full-page PNG) and log the URL, scroll width and viewport width to `web/test-results/` (or `SCREENSHOT_DIR`) without hiding the original error; both `ranking-phone.mjs` and `viewer.mjs` wrap their bodies. The GitHub workflow uploads `web/test-results/` with `actions/upload-artifact@v4` when the job fails, prints the Next.js server log on failure, runs `npm run test:payloads`, `npm run test:integrity` and `python3 -m oso.integrity` (from the repo root), and uses Node 24. The phone test fetches `secondlook.json` and `review_queue.json` and checks at 390x844 that the common-mode map card count and mismatch count match the payload, the extended validation panel shows the selected variant, status and sector count, every new-dip pixel cell says "not a planet confirmation" and the cell count matches the payload, `/review` lists the guarded queue without overflow, positive confirmation phrases or missing triage badges, and `/changes` has the heading, snapshot cards, all-payload hashes, provenance manifest bundle hash and match status, footer bundle hash and no payload error banner. It also route-mocks `/review` and `/review/[key]` with a synthetic single-transit candidate and with malformed/hostile rows, checking the pixel verdict, confirmation guard, map, sanitized labels and counts; on the synthetic candidate it changes all four triage statuses, saves and clears a note, reloads to check persistence, downloads JSON and CSV exports, checks the pixel verdict never changes and checks formula-prefix and no-claim output. Untested: GitHub Actions itself was not run from this sandbox, so artifact upload and the server-log step are checked by file content only; a forced local failure exited 1 and saved a failure screenshot; a failure before a page exists has no screenshot, only the artifact warning and server log; the phone test uses Chromium mobile emulation, not a physical phone; the synthetic route-mock stays as the fallback and hostile-payload check, while the normal served-fixture detail path is covered without a mocked route (see the next round); `/review` still has no canonical single-transit candidate.

**Sensitivity pass (detrending window and local-depth aperture).** The pass tests five
alternatives on the same 10 pinned cached sectors, the same 3 sampled-time positions, the
same 0.96–12 h duration grid and the same 300, 600, 1200 and 2400 ppm depths (120
injections per depth) with the real background coincidence check: 2.4-day and 1.4-day
detrending windows (same aperture), `in_frac` 0.40 and 0.35 (same wings), and wider wings
`out_in = 0.60`, `out_out = 2.5`. The rule is: keep a variant only if its background
coincidence count (`n_background`) and `n_background_sites` do not rise at any of the four
depths, recovery does not fall at 300, 600 or 1200 ppm, and recovery rises at one of those
three depths. Every variant failed:

| Configuration | Recovery at 300/600/1200/2400 ppm | Background excluded | Background sites | Decision |
| --- | --- | --- | --- | --- |
| Baseline 1.8 d, in_frac 0.45 | 2 / 16 / 53 / 70 | 5 / 7 / 6 / 7 | 15 / 14 / 13 / 11 | kept |
| Window 2.4 d | 1 / 13 / 48 / 67 | 5 / 9 / 7 / 8 | 18 / 18 / 17 / 12 | rejected: 600 background count rose; recovery fell at all three target depths |
| Window 1.4 d | 2 / 18 / 47 / 71 | 5 / 8 / 5 / 6 | 10 / 10 / 8 / 8 | rejected: 600 background count rose; 1200 recovery fell |
| in_frac 0.40 | 2 / 14 / 51 / 71 | 5 / 8 / 6 / 6 | 15 / 14 / 13 / 11 | rejected: 600 background count rose; 600 and 1200 recovery fell |
| in_frac 0.35 | 2 / 14 / 47 / 70 | 5 / 8 / 7 / 6 | 13 / 12 / 11 / 9 | rejected: 600 and 1200 background counts rose; recovery fell |
| Wings 0.60–2.5 | 1 / 15 / 55 / 72 | 6 / 8 / 4 / 7 | 14 / 14 / 12 / 10 | rejected: 300 and 600 background counts rose; 300 and 600 recovery fell |

The wider-wing variant gains 2 recoveries at 1200 ppm and lowers the 1200 ppm background
count from 6 to 4, but it raises the 300 and 600 ppm background counts (5→6 and 7→8) and
loses recovery there, so it is rejected. No production constant changed. The pass is stored
in `validation.sensitivity_pass` with each variant's full summary and the rejection reason.
The hidden risk is that the rule uses the same small pinned grid for every variant; a
change that helps only at other noise levels or transit shapes would not be kept. The
pass now runs before the star scan inside `run_longsearch`: an accepted variant becomes
the active config (normalised by `_normalise_search_config`, stored in
`settings.search_config`, `pool_snr`, `detection_snr` and `validation.search_config_used`)
and drives detrending, the local-depth aperture, the matched-filter cuts and pairing.
The regression test searches one cached star with the baseline config, a 2.4-day window
and `in_frac` 0.35 and checks that the event list changes; a second test mocks an accepted
`window_2.4` result and checks that it becomes the active config. The baseline (1.8-day
window, `in_frac` 0.45, pool 3.5σ, detection 7.0σ) is still the canonical longsearch
config because no variant in that pass passed the rule; the lower-threshold second look
below did accept one variant on its own validation.

**Validation.** Box dips are injected at three positions (30%, 50% and 70% of the longest
segment; if a position lands inside a short data gap it is moved to the nearest sampled
time with enough in-transit and out-of-transit cadences) in the same 10 pinned real cached
sectors used in the previous round (so counts stay comparable across rounds; median noise
near 1000 ppm, close to the archive median of 1059 ppm), then processed by the same detrending, 3.5σ matched filter,
residual veto and multi-duration trapezoid refinement. Recovery requires the
matched-filter peak within 0.5 duration, the refined time within 0.5 duration, a fitted
duration within 0.5–1.8× the injected duration and local SNR ≥ 7. A recovery is excluded
as a background coincidence when the un-injected sector at the same time and fitted
duration already has local depth SNR ≥ 7 and at least half the recovered depth; the
excluded counts are reported separately. Clean additionally requires the residual veto and
the real centroid test to pass. Median recovered depth fraction is computed over genuine
recoveries only. The 30 trials per duration and depth give:

| Depth | 1.92 h | 4.08 h | 7.92 h | 12.0 h | All |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 300 ppm | 0/30 | 0/30 | 1/30 | 1/30 | 2/120 (1.6%) |
| 600 ppm | 1/30 | 5/30 | 5/30 | 5/30 | 16/120 (13.3%) |
| 1200 ppm | 11/30 | 12/30 | 16/30 | 14/30 | 53/120 (44.1%) |
| 2400 ppm | 17/30 | 18/30 | 18/30 | 17/30 | 70/120 (58.3%) |

The clean counts are 1, 12, 47 and 65 of 120 (truncated rates 0.8%, 10.0%, 39.1% and
54.1%). The 25 recoveries already present in the un-injected baseline (5, 7, 6 and 7 at
300, 600, 1200 and 2400 ppm) are excluded as background coincidences; median recovered
depth fractions are over genuine recoveries only. The gain at 1200 and 2400 ppm comes from
fixing the test fixture: previously 4 injections landed inside a short data gap in one
sector and could not be recovered; they now land at the nearest sampled valid time. No
detection cut was relaxed. The sampled sectors have median noise near 1000 ppm per
2-minute cadence (archive median 1059 ppm), and the 1.8-day filter attenuates long dips.
A direct 12-hour injection check at 600, 1200 and 2400 ppm (90 injections per window,
measured at the true time and duration with the same local aperture) gives median
recovered depth fractions of 0.6079 at 1.8 days, 0.8371 at 2.4 days and 0.9399 at
3.0 days, while matched-filter peaks at the injected time are 56/90, 56/90 and 55/90.
Wider windows preserve more depth but recover no more peaks, so the 1.8-day window is
kept. The block is stored in `validation.injection_recovery.attenuation_check`.
Single-dip sensitivity is therefore low and complete only for deep events. Individual
transits of OSO-001 (724 ppm) are below the per-event threshold and remain detected only by
the stacked periodic pipeline. The validation block also records the existing-ephemeris
counts (1,024 of 1,233 events on 146 stars) and the systematics control counts (119
common-mode, 27 trend-vetoed, 1 event ending as `blend_or_off_target`; 22 existing-signal
events also carry a hard centroid flag). The sensitivity pass on the detrending window and
local-depth aperture is stored in `validation.sensitivity_pass`; all five alternatives were
rejected and the baseline was kept (see the sensitivity table above).

**Second-event follow-up and lower-threshold second look.** `python -m oso secondlook`
does two checks and writes `results/secondlook.json` plus the web copy. No entry is a
planet confirmation. (a) Repeat check: for OSO-273 (TIC 143205487) and OSO-045 (TIC
78055898), Sectors 108 and 109 are searched with the baseline config (1.8-day window,
`in_frac` 0.45, pool 3.5σ, detection 7.0σ). The primary event is excluded; a dip is a
repeat candidate only when it is reported at SNR ≥ 7, passes the standard residual veto,
has no hard centroid flag, is not common mode, and matches the primary duration and depth
(`_pair_duration_ok`). The common-mode count uses the canonical reported events pool
(canonical reported events, all at SNR ≥ 7; the pool filter is SNR ≥ 5, depth below the
coincidence depth limit, non-known stars, ±0.5 d) so it mirrors the main search. Result:
**0 repeat candidates for both stars**. OSO-273 has one similar dip at BJD 4305.06 (1,708
ppm, 3.31 h, SNR 18.54) but it is common mode with 20 coincident stars; OSO-045 has no
similar dip above SNR 5. It does have one similar dip at BJD 4296.54 (3,159 ppm, 3.91 h,
SNR 5.21), below the detection cut; it is common mode with 10 coincident stars, so it is
not counted as a repeat. The
sector reports show both Sectors 108 and 109 present for OSO-273 and all six expected
sectors for OSO-045 (with Sectors 108 and 109 short on cadence count). (b) Lower-threshold
validation: five variants change the matched-filter pool cut and/or the local-depth
detection cut on the same 10 pinned sectors and 120 injections per depth, with the same
acceptance rule as the main sensitivity pass (no rise in background coincidences or sites
at any depth, no fall in 300, 600 or 1200 ppm recovery, gain at one of those depths):

| Variant | Pool σ | Detection σ | Recovery 300/600/1200/2400 ppm | Background excluded | Background sites | Decision |
| --- | ---: | ---: | --- | --- | --- | --- |
| Baseline | 3.5 | 7.0 | 2 / 16 / 53 / 70 | 5 / 7 / 6 / 7 | 15 / 14 / 13 / 11 | reference |
| `det_6.75` | 3.5 | 6.75 | 2 / 17 / 54 / 70 | 5 / 7 / 6 / 7 | 15 / 14 / 13 / 11 | **accepted** (gain at 600 and 1200 ppm) |
| `pool_3.0` | 3.0 | 7.0 | 3 / 18 / 53 / 71 | 6 / 8 / 8 / 9 | 15 / 14 / 13 / 11 | rejected: background count rose at all four depths |
| `pool_2.75` | 2.75 | 7.0 | 3 / 18 / 54 / 71 | 11 / 12 / 8 / 11 | 15 / 14 / 13 / 11 | rejected: background count rose at all four depths |
| `pool_3.0_det_6.5` | 3.0 | 6.5 | 3 / 23 / 54 / 71 | 6 / 8 / 8 / 9 | 15 / 14 / 13 / 11 | rejected: background count rose at all four depths |
| `pool_2.75_det_6.0` | 2.75 | 6.0 | 6 / 26 / 56 / 71 | 11 / 12 / 8 / 11 | 15 / 14 / 13 / 11 | rejected: background count rose at all four depths |

Only `det_6.75` passes: it gains 1 recovery at 600 ppm and 1 at 1200 ppm with unchanged
background counts and sites. Every variant that lowers the pool cut raises background
coincidences, so none of those is kept. The accepted config is used for the unflagged
re-search: all 193 unflagged survey stars (386 cached Sectors 108 and 109, 5,436,739
cadences) are scanned with `det_6.75`. At the 6.75σ detection cut 90 events are kept; 10
are new compared with the canonical event list (same id, sector and time within 1.5 fitted
durations) and all 10 are classified `common_mode_suspect`; there are 0 new single-transit
candidates and 0 new long-period pairs. None is promoted: every row has `promoted: false`,
the top-level status is `validated_lower_threshold_not_promoted`, and the canonical
ranking, counts and labels are unchanged. If no variant passed validation, the mildest
lower-threshold variant (`pool_3.0`) would run only as a diagnostic scan with
`diagnostic_only: true` and no promotion. Limits: the validation grid is the same 10
pinned sectors, the repeat check uses the canonical event pool as its common-mode screen,
and the unflagged re-search covers only the 193 unflagged stars in Sectors 108–109.

### 4e. Global period-alias and harmonic search (inconsistent signals)

The extended-baseline refinement (§4b) searches only within ±1.5% in frequency of each
54-day candidate period, so a true period at a harmonic multiple, submultiple or
sampling-window alias remains out of reach. `python -m oso aliassearch` re-searches the
29 stars labelled `inconsistent_signal` over every cached sector (147 sectors,
2,256,953 cadences, baselines 51.9–2,934.4 days) without that restriction. It is a
diagnostic stage: `oso all` runs it after `oso longsearch`; it needs no network, writes
`results/aliassearch.json` (copied to `web/public/data/aliassearch.json`), does not
change any star label, and no candidate is a confirmed planet. Without `--force` an
existing file is reused only when the stored method string, settings and ordered star
IDs match (and the web copy is restored from it if missing or stale); `--limit N`
analyses the first N inconsistent signals and writes only `results/aliassearch.limitN.json`;
`--force` recomputes. This run took 183 s with 4 workers and tested 3,458 candidate periods.

**Coherent variability.** Every cached sector is stitched from
`data/cache/proc/tic_{tic}_s{sector}.npz` (raw normalised flux and the standard
flattened residual). The raw flux is binned to 20 minutes and a global Lomb–Scargle
periodogram is computed over 0.05–30 days with frequency step 1/(5 × baseline); the three
highest separated peaks (1% separation) are kept, and the top peak is refined on a
61-point grid within ±1.5 frequency steps. At the refined period P_var, each sector is
fitted with a Fourier series (fundamental + 4 harmonics, ordinary least squares, 4σ
clipping, refit), giving the fundamental amplitude and phase per sector, the median
sector scatter before and after the fit, and the raw robust scatter of the stitched
light curve. A star counts as coherent variability when all of these hold:

* Lomb–Scargle power at P_var ≥ 0.20 (evaluated exactly at the refined period);
* median sector fundamental amplitude ≥ 1000 ppm;
* fraction of raw scatter explained, 1 − (median sector RMS after / raw robust σ)², ≥ 0.50;
* per-sector circular phase scatter (from the resultant length R of the sector phases) ≤ 45°;
* at least max(2, ceil(0.6 × n_sectors)) sectors have a fundamental amplitude above 30% of
  the median sector amplitude.

**Alias and harmonic family.** Base periods are the stored signal period, the 54-day
survey Lomb–Scargle period (`ls.period`), the global LS peak from the previous step and
up to five stored BLS peaks (deduplicated within 0.4%). Each base contributes itself,
eight ratios (×2, ×3, ×4, ÷2, ÷3, ÷4, 3/2, 2/3) and sampling-window aliases
|1/P ± m/T| for T = 1, 13.7, 27.4 and 365.25 days and m = 1, 2. Periods below
max(0.2 days, 1.3 × signal duration) or above baseline/2.05 are dropped, and candidates
within 0.4% of an earlier period are removed (first source wins). This gives 70–162
candidates per star and 3,458 in total; 103 of them refine to within 0.5% of the stored
period and are marked as the original ephemeris.

**Refinement and dip measurement.** The standard flattened residual (`resid`) is binned
to 10 minutes. Each family period is refined with the phase-coherent local BLS of §4b
(`extension.refine_ephemeris`: ±1.5% in frequency, coarse/fine/ultra-fine passes) using
trial durations min(signal duration, 0.3 P). Every predicted epoch is measured with
`transit.measure_events` (local linear baseline, in-transit ±0.45 duration, wings
0.65–2.0 duration) and summarised with `transit.summarize_events` (weighted mean depth,
per-epoch error, per-sector depths, odd/even test). A candidate period passes the base
checks only when:

* at least 3 covered epochs and at least 3 individually detected epochs (depth ≥ 2.5σ),
  with detection fraction ≥ 0.25;
* weighted mean depth SNR ≥ 7 and positive mean depth;
* no epoch-depth scatter: not (reduced χ² > 5 and fractional RMS > 25% of the mean depth);
* no odd/even mismatch: not (> 3.5σ and > 15% different);
* no sector inconsistency: not (> 3σ and > 30% different);
* fitted duration ≤ 0.45 P.

**Harmonic-subset and off-phase checks.** Candidates that pass the base checks are
tested further on the same binned residual:

* *Original ephemeris.* A refined period within 0.5% of the stored signal period is
  marked as the original ephemeris and never counts as a resolution (103 candidates).
* *Off-phase dip scan.* Phases from 2.5 durations after the primary to 2.5 durations before
  it are scanned with boxes and local baselines; phases within 1.5 durations of 0.5 are
  excluded from the non-half grid (the secondary's wings would bias a box there), and
  phase 0.5 is measured separately as a possible secondary. The phase step is
  max(0.5 × duration/P, 0.004), capped at 241 phases spanning the full grid. A non-primary
  dip with SNR ≥ 5 and depth ≥ 15% of the primary rejects the candidate; a phase-0.5
  secondary with SNR ≥ 5 and depth ≥ 5% of the primary is allowed and recorded. The
  secondary baseline reaches 2 durations from phase 0.5, so it is measured only when
  duration/P < 0.2. A candidate too wide for both tests (no non-primary phase left and
  no measurable secondary, i.e. duration/P ≥ 0.2) fails as `off_phase_unverifiable`
  instead of passing without the strict checks.
* *Original-dip capture.* Dips detected at the stored ephemeris on the binned residual
  (depth SNR ≥ 3) are collected. At least 80% of them must fall within
  max(0.75 × candidate duration, 0.5 × original duration, 0.02 days) of the candidate's
  primary or secondary phase. A period that predicts only a subset of the original dips
  (for example a harmonic multiple of the stored period) fails this test.

**Outcomes.** A star is `resolved_period` if at least one candidate passes every cut
(best ranked by detected epochs, depth SNR and reduced χ²), otherwise
`resolved_variability` if the variability cuts pass, otherwise `unresolved`. The payload
records the variability metrics, the period-search rejection counts, the best failed
candidate, and the resolution note. Rejection counts in this run (a candidate can have
several reasons): `sector_inconsistent` 2,329; `depth_scatter` 2,304; `depth_snr_low`
1,683; `detection_fraction_low` 1,383; `fewer_than_3_detected_epochs` 1,121;
`odd_even_mismatch` 1,017; `fewer_than_3_covered_epochs` 522;
`matches_original_ephemeris` 103; `original_dips_unexplained` 20; `off_phase_dips` 16.
No candidate needed the `off_phase_unverifiable` cut in this run.

**Result: 0 consistent periods, 12 resolved as coherent variability, 17 unresolved.**
No alias or harmonic period produced consistent dips that also capture the original
dips. The locally consistent harmonic subsets failed the off-phase scan and original-dip
capture: OSO-041 (2 candidates failed original-dip capture, 1 also had an off-phase dip;
includes 30.83 d = 6 × P₀ and 46.24 d = 9 × P₀), OSO-048 (5 by both), OSO-051 (4 by the
off-phase scan, 5 by capture), OSO-054 (1 by both), OSO-057 (2 by both) and OSO-062 (3 by
the off-phase scan, 5 by capture). Every other candidate failed depth scatter, sector consistency,
detection fraction, epoch coverage or depth SNR (or was the stored ephemeris itself).

| Star | TIC | P₀ (d) | P_var (d) | P₀ / P_var | LS power | Amplitude (ppm) | Explained | Phase scatter | Sectors with signal |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| OSO-039 | 139758317 | 0.7881 | 0.7881 | 1.000 | 0.412 | 3,883 | 0.616 | 12.2° | 5/6 |
| OSO-040 | 92880889 | 0.6906 | 1.3876 | 0.498 | 0.360 | 3,475 | 0.533 | 17.5° | 6/6 |
| OSO-043 | 139827347 | 0.9099 | 0.9108 | 0.999 | 0.668 | 1,695 | 0.747 | 6.4° | 5/5 |
| OSO-044 | 24449149 | 0.6966 | 1.3946 | 0.499 | 0.766 | 1,548 | 0.815 | 7.5° | 5/5 |
| OSO-045 | 78055898 | 12.9936 | 4.0194 | 3.233 | 0.644 | 34,021 | 0.943 | 13.2° | 5/6 |
| OSO-049 | 178350442 | 15.0973 | 3.3279 | 4.537 | 0.857 | 18,542 | 0.984 | 6.6° | 5/5 |
| OSO-051 | 146422354 | 21.3912 | 10.2412 | 2.089 | 0.456 | 4,042 | 0.794 | 20.8° | 4/4 |
| OSO-055 | 146380072 | 9.8104 | 1.3043 | 7.521 | 0.450 | 3,078 | 0.565 | 15.9° | 5/5 |
| OSO-058 | 179049597 | 13.1069 | 6.1809 | 2.121 | 0.404 | 2,939 | 0.811 | 19.1° | 5/6 |
| OSO-060 | 229080275 | 9.1241 | 3.0467 | 2.995 | 0.828 | 4,091 | 0.898 | 2.3° | 5/5 |
| OSO-061 | 149075809 | 15.7441 | 5.5547 | 2.834 | 0.506 | 1,376 | 0.549 | 20.0° | 3/4 |
| OSO-062 | 49614743 | 23.7906 | 3.2869 | 7.238 | 0.417 | 4,130 | 0.677 | 15.7° | 4/5 |

P₀ is the stored transit-like period and P_var the fitted smooth-variability period. A
ratio within 2% of an integer 1–8 is named `same_period` (1) or `harmonic_mx`; 0.5 is
`half_period_alias`; everything else is `unrelated`. The 17 unresolved stars
(OSO-041, OSO-042, OSO-046, OSO-047, OSO-048, OSO-050, OSO-052, OSO-053, OSO-054,
OSO-056, OSO-057, OSO-059, OSO-063, OSO-064, OSO-065, OSO-066, OSO-067) each fail at
least one variability cut (most fail amplitude, explained scatter or LS power; OSO-042,
OSO-056, OSO-059 and OSO-065 also fail phase scatter; OSO-056 also fails the sector
count; OSO-063 and OSO-067 have only two sectors and a 52–54-day baseline) and have no
consistent period.

**OSO-045 · TIC 78055898.** Six cached sectors (5, 6, 32, 107, 108, 109; 86,108
cadences; baseline 2,907.3 days) show smooth variability at P_var = 4.0194 days, close
to the 54-day survey LS period 4.0136 days (power 0.951, amplitude 48,226 ppm in the
54-day record). The stitched global fit gives LS power 0.644, median sector fundamental
amplitude 34,021 ppm (single-sinusoid global amplitude 29,739 ppm), 94.3% of the raw
robust scatter 22,058 ppm explained, median sector scatter falling from 29,380 to
5,275 ppm, phase scatter 13.2° and amplitude in 5 of 6 sectors. The stored signal at
P₀ = 12.9936 days has hard flags `inconsistent_transit_depths` (reduced χ² 229, RMS
255% of the mean) and `sector_inconsistent` (Sector 108 9,246 ppm vs Sector 32
−248 ppm, 12.7σ), plus warning flags for the off-phase scan and odd/even mismatch; its
12.9936-day BLS peak is not supported by coherent dips. Of 126 alias/harmonic candidates
(seven bases; 2 match P₀ within 0.5%), 0 passed. The nearest failed candidate is
6.4830 days (signal ÷ 2): 19 covered and 9 detected epochs, mean depth 420.5 ppm, depth
SNR 10.6, but reduced χ² 14.3 and RMS 152% (depth scatter). P₀ / P_var = 3.233 is
unrelated to an integer harmonic within 2%. OSO-045 is therefore resolved as coherent
stellar variability; the 12.9936-day transit-like ephemeris is not supported, the label
stays `inconsistent_signal`, and it is not a planet. Spots, pulsation or a close binary
can all produce such smooth variability; the light curve alone does not decide which.

### 4f. Follow-up dossiers (planet candidates)

`python -m oso dossier` reads `results/vetted_raw.json` and `results/pixel_check.json`
(no network) and builds one dossier for each planet candidate (the 6 records labelled
`planet_candidate`). It writes `results/dossiers.json` and copies it to
`web/public/data/dossiers.json`. It always recomputes because the dates depend on the
planning start: `--start <ISO UTC>` sets the start (default: current time), and the
committed payload used `--start 2026-12-30T00:00:00Z` (window 2026-12-30 00:00 UTC to
2027-12-30 00:00 UTC). `--limit N` processes the first N planet candidates and writes
only `results/dossiers.limitN.json`. The run takes about 4 s. **These dossiers are
planning aids: no observations are taken or scheduled, and no candidate is a confirmed
planet.**

**Transits and visibility.** Each predicted mid-transit time is t0 + E·P, with t0 stored
in BTJD (BJD − 2457000, TDB); times are converted to UTC for display. Every predicted
transit whose mid-transit falls in [start, start + 365 days) is screened at each of the
nine approximate site coordinates with astropy AltAz (IERS tables bundled with astropy,
no network, standard refraction model): predicted UT1 − UTC (about −0.12 s in this
window) is applied and polar motion falls back to the table average outside the bundled
range, which shifts altitudes by far less than a degree. A transit counts as observable at a site when
the target altitude is ≥ 30° and the Sun altitude is ≤ −12° at predicted mid-transit.
The transit window shown on the dashboard is mid-transit ± half the stored duration.
Up to 8 next observable transits are listed per candidate, with every passing site's
altitude, airmass and Sun altitude; per-site rows count observable transits, give the
next observable date and the maximum altitude. Weather, moonlight, pointing limits,
aperture, instrument availability and telescope time are ignored. Dates assume a
constant period and drift if P is slightly off or transit-timing variations exist.

| Site id | Observatory | Country | Lat. (°) | Lon. (°) | Elev. (m) |
| --- | --- | --- | ---: | ---: | ---: |
| lco | Las Campanas Observatory | Chile | −29.014 | −70.692 | 2,380 |
| paranal | Paranal Observatory | Chile | −24.627 | −70.404 | 2,635 |
| ctio | Cerro Tololo Inter-American Observatory | Chile | −30.165 | −70.806 | 2,207 |
| sutherland | Sutherland (SAAO) | South Africa | −32.380 | 20.811 | 1,760 |
| siding_spring | Siding Spring Observatory | Australia | −31.273 | 149.061 | 1,165 |
| la_palma | Roque de los Muchachos Observatory | Spain | 28.760 | −17.892 | 2,396 |
| mcdonald | McDonald Observatory | USA | 30.671 | −104.022 | 2,070 |
| kitt_peak | Kitt Peak National Observatory | USA | 31.958 | −111.597 | 2,096 |
| mauna_kea | Mauna Kea Observatory | USA | 19.826 | −155.474 | 4,205 |

**Radial velocity.** The stellar mass is estimated from TIC values as
M★ = 10^(log g − log10 27400) · R★² in solar units. For a circular, edge-on orbit with a
companion much lighter than the star, the stellar velocity semi-amplitude is
K = 28.4329 · M★^(−2/3) · (P/365.25)^(−1/3) m/s for a 1 M♃ companion, scaled to 1 M⊕
(÷ 317.83) and 10 M⊕ (× 10 / 317.83). The epoch estimate for a 5σ detection of a
10 M⊕ companion at 1.5 m/s per-epoch precision is N = ceil[2 · (5 · 1.5 / K₁₀)²], and
the recommendation is max(12, 2N) spectra over at least three orbits, including
in-transit and out-of-transit points. The dossier text calls for a high-resolution
optical spectrograph with about 1.5 m/s stability (for example ESPRESSO, EXPRES, NEID
or MAROON-X) and for activity indicators and line bisectors to rule out stellar
activity. Stellar mass (about 10–20% uncertainty from log g and radius), activity,
rotation, instrument systematics and cadence limit real precision; the epoch counts
are benchmarks, not guarantees.

**Imaging.** The screening benchmark is to detect companions Δmag ≥ 5 at 0.1–1.5″ with
speckle or adaptive optics, plus wide-field imaging out to 21″ (about one TESS pixel).
Findings are assembled from Gaia RUWE > 1.4 (`high_ruwe`), Gaia neighbours inside 21″
(ΔG < 6 gives `bright_neighbor_inside_pixel`, otherwise `faint_neighbor_inside_pixel`),
VSX or ASAS-SN variable neighbours inside the pixel (`vsx_neighbor_inside_pixel`,
`asassn_neighbor_inside_pixel`), the centroid warning (`centroid_warning`, > 4σ and
< 0.02 px, or wherever the vetting flag fired) and any non-on-target pixel verdict
(`pixel_check_inconclusive`, `pixel_check_off_target`, `pixel_check_no_data`). High RUWE
hints at an unresolved companion; a neighbour inside the pixel can dilute or mimic the
transit; VSX variables near the aperture must be imaged to check which star dims. Real
contrast and inner-working-angle requirements depend on instrument, star and conditions.

| OSO ID | TIC | Observable / predicted transits | Sites observable | Best site (count) | Next observable mid-transit (UTC) | K(10 M⊕) (m/s) | 5σ epochs (plan) | RUWE · Gaia neighbours in pixel · crowding 21″ | Findings |
| --- | --- | ---: | ---: | --- | --- | ---: | ---: | --- | --- |
| OSO-001 | 121589312 | 10 / 22 | 9 | Siding Spring (4) | 2027-01-01 13:16:14 (Siding Spring, 70.9°) | 2.255 | 23 (46) | 3.30 · 0 · 0.000 | high_ruwe, pixel_check_inconclusive |
| OSO-002 | 33552799 | 254 / 489 | 9 | Paranal (72) | 2026-12-30 16:19:19 (Siding Spring, 49.2°) | 6.901 | 3 (12) | 1.74 · 4 · 0.045 | high_ruwe, bright_neighbor_inside_pixel, vsx_neighbor_inside_pixel (ROT, P = 0.78671 d, 11.5″) |
| OSO-003 | 24399433 | 336 / 674 | 7 | Cerro Tololo (105) | 2026-12-30 06:11:19 (Cerro Tololo, 56.6°) | 7.687 | 2 (12) | 1.003 · 1 (12.07″, ΔG 5.12) · 0.009 | bright_neighbor_inside_pixel |
| OSO-004 | 441507299 | 3 / 10 | 8 | Paranal (2) | 2027-01-25 02:46:41 (Paranal, 44.2°) | 1.517 | 49 (98) | 8.40 · 0 · 0.000 | high_ruwe, pixel_check_inconclusive, centroid_warning |
| OSO-005 | 441128616 | 9 / 22 | 8 | Siding Spring (4) | 2027-02-21 19:13:16 (Sutherland, 31.6°) | 2.187 | 24 (48) | 0.869 · 2 (9.24″, 13.25″) · 0.006 | bright_neighbor_inside_pixel, pixel_check_inconclusive, centroid_warning |
| OSO-006 | 24623618 | 5 / 10 | 6 | Cerro Tololo (2) | 2027-01-17 02:56:34 (Cerro Tololo, 85.3°) | 1.781 | 36 (72) | 0.984 · 2 (12.63″, 14.94″ ΔG 2.64) · 0.088 | bright_neighbor_inside_pixel, vsx_neighbor_inside_pixel (ROT, 15.1″), pixel_check_inconclusive, centroid_warning |

Counts over all six candidates: 1,227 predicted transits and 617 observable transits in
the committed window; every candidate has at least one observable transit. OSO-005's
next predicted transit (2027-01-01 15:21:41 UTC, altitude below 30° or Sun above −12°
at all sites) is not observable; its first observable transit is 2027-02-21 19:13:16 UTC
at Sutherland. OSO-002 has four Gaia neighbours inside the pixel (separations 5.84″,
6.09″, 9.88″ and 10.79″; the closest in brightness is ΔG 3.46 at 10.79″) and a VSX
ROT neighbour at 11.51″; OSO-006's VSX ROT neighbour at 15.13″ is the bright Gaia
neighbour at 14.94″ (ΔG 2.64). OSO-002 and OSO-003 have pixel verdict `on_target`
(not a confirmation); the pixel check is inconclusive for OSO-001, OSO-004, OSO-005 and
OSO-006. A background neighbour or a bound companion can still mimic or dilute a
transit even when the pixel centroid agrees with the target within this screen.

## 5. Classification rules

Labels are applied in this priority order; the first match wins. Every test that fires
adds a flag (hard or warning) with its measured value, which is shown on the candidate
page and stored in `results/candidates.json` / `results/candidates.csv`.

1. **known_object** – target is a TOI host, confirmed-planet host, planet entry on
   ExoFOP, or matches VSX, ASAS-SN or Gaia DR3 variability.
2. **reported_candidate** – ExoFOP lists a community TOI (CTOI) but no archive TOI or
   planet.
3. **eclipsing_binary_candidate** – any hard eclipsing-binary indicator:
   * mean depth > 3% (30,000 ppm);
   * implied radius > 2.5 R♃ (assuming the transit is on the target star);
   * secondary eclipse at phase 0.5 with SNR > 4 and depth > 5% of the transit depth;
   * an off-phase scan dip with SNR ≥ 8 and depth ≥ 5% of the transit depth (too deep
     for a planet's TESS-band thermal emission; dimmer off-phase dips are a warning);
   * odd/even depth difference > 3.5σ and > 15% of the mean depth (hard only when the
     signal is coherent: if the depth differs between sectors by > 3σ and > 30%, or the
     folded curve shows out-of-transit modulation, the odd/even split is downgraded to a
     warning because it is part of the same incoherence);
   * V-shaped trapezoid fit (ingress fraction > 0.38) when depth > 0.3%.

   Confidence: **strong** needs SNR ≥ 15 and at least two indicators, **moderate** needs
   SNR ≥ 10; both need ≥ 2 transits. Single-transit events, and signals whose depth or
   shape is inconsistent across epochs or sectors (`inconsistent_transit_depths`,
   `sector_inconsistent`, `not_transit_shaped`), are capped at **low**.
4. **blend_candidate** – photocenter shift > 4σ and > 0.02 px, or a close bright Gaia
   neighbour (within 15″, ΔG < 2.5).
5. **inconsistent_signal** – epoch-depth scatter (reduced χ² > 5 **and** fractional RMS
   scatter > 25% of the mean depth, with ≥ 3 transits; χ² > 3 alone is a warning),
   depth differs between sectors (> 3σ and > 30%), not transit-shaped (trapezoid depth
   < 30% of the event depth), or no periodic signal repeats at the refined period on the
   extended baseline.
6. **planet_candidate** – none of the above, BLS depth SNR ≥ 7.5 and ≥ 2 transits.
   * **strong:** SNR ≥ 10, ≥ 3 transits, at least two sectors, and no warnings other
     than crowded aperture, RUWE or duration anomaly.
   * **moderate:** SNR ≥ 8.5, ≥ 3 transits, and no two-transit, off-phase-dip,
     VSX/ASAS-SN-neighbour, centroid-significance, out-of-transit-modulation
     (`phase_curve_modulation`) or depth-scatter (`depth_scatter`) warning.
   * **low:** everything else that passes the basic cuts.
7. **variable_candidate** – no stronger transit label, but a coherent Lomb–Scargle
   signal (FAP < 1e-6, power > 0.1, amplitude > 1200 ppm) and no catalogue match. A period
   at the long-period search limit (> 0.98 × p_max) adds a warning. Strong variability
   outranks a weak transit result, so such a star is a variable candidate, not a weak
   signal.
8. **weak_signal** – SNR < 7.5, or a single transit with no hard eclipsing-binary,
   blend or inconsistency flag and no strong variability.

Additional warnings (do not change the label on their own, but block "moderate" and
"strong" planet confidence where noted above): depth scatter (χ² > 3),
`phase_curve_modulation`, mildly V-shaped fits at low depth, marginal SNR, single-sector
measurements, two transits, Gaia RUWE > 1.4, crowding > 20%, duration anomaly,
`centroid_high_sigma` (> 4σ significance but a fitted offset below 0.02 px), nearby
VSX/ASAS-SN variables and ExoFOP-listed non-planet entries.

**Honesty rules.** No signal is called a planet. Labels are "planet candidate",
"eclipsing binary candidate", "variable candidate", "blend candidate" or
"inconsistent signal". A "new" candidate means it was absent from the catalogues
checked at the snapshot date (2026-12-27); it does not rule out unpublished work.

## 6. Validation

`python -m oso validate` runs the search code on data with known answers
(`results/validation.json`). Percentages in this section are truncated, never rounded
up:

* **Positive control:** five known TOIs are re-searched in a single sector and matched
  against the known period within 2%. Four of five are recovered. The miss (TOI 880.02,
  TIC 34077285, P = 2.574 d) has a stronger 6.39 d peak in the same sector, which
  dominates the periodogram; this is a known limitation of a single-sector blind search.
* **Injection–recovery:** trapezoidal transits are injected into real cleaned TESS light
  curves at 300, 600 and 1200 ppm. Recovery rates are 5/8, 8/8 and 8/8. Shallow planets
  near the noise floor are therefore missed, and completeness at 300 ppm is partial.
* **Multi-year baseline and false-positive injections:** the multi-year stage uses the
  four quietest `weak_signal` stars with at least four cached SPOC sectors and baselines
  of at least 3 years: OSO-157 (TIC 37879043; sectors 6, 33, 108, 109; 7.88 yr),
  OSO-159 (TIC 49614495; same sectors; 7.88 yr), OSO-160 (TIC 127262002; sectors 34,
  61, 108, 109; 5.79 yr) and OSO-153 (TIC 98827724; sectors 4, 31, 108, 109; 8.03 yr).
  Synthetic signals are added to the uncorrected cached `flux`, re-flattened per sector
  with the survey 0.75-day filter, stitched, and vetted and classified with the
  extended-baseline code at the known injected ephemeris (`transit.vet_transit_signal`
  and `classify.classify_candidate` with an empty known-object dict). The 256 main cases
  test multi-year vetting and classification at the known ephemeris; a separate 12-case
  blind subset tests period discovery for 3–20 d at 600 ppm (see below). Each star has four fixed ephemerides, one per
  period bin 3–5, 5–10, 10–20 and 20–40 days (centers 3.9, 7.1, 14.2 and 28.3 days with
  a deterministic ±5% offset; periods 3.70–29.72 d). Duration follows the survey law
  `clip(0.10 (P/3.7)^(1/3) R_*^(2/3), 0.05, 0.22)` d, and the epoch maximizes fully
  covered transits with out-of-transit baselines inside the observed sectors. Covered
  transits are 22–26, 13–16, 7–8 and 4 per ephemeris, grouped as 1–4, 5–9, 10–19 and
  20+ transits. Each case records the label, confidence, hard/warning flags, event
  and shape metrics, centroid shift, and whether the signal was detected (event depth
  SNR ≥ 7.5 and ≥ 2 detected epochs); a case is `recovered` when its label equals the
  expected class (`planet_candidate`, `eclipsing_binary_candidate` or `blend_candidate`)
  and `rejected` (also published as `not_planet_candidate`) when it is not labelled
  `planet_candidate`; for planet injections this is the planet-miss rate. Every slice
  publishes `n`, `recovered`, `rate`, `detected`, `detection_rate`, `rejected`,
  `rejection_rate`, `not_planet_candidate`, `not_planet_candidate_rate` and
  `label_counts`; binary slices also split by channel. Covered-transit slices are 1–4,
  5–9, 10–19 and 20+; a zero-transit case would be counted in 1–4 so slice counts always
  sum to the overall n. The `/methods` page shows each slice's recovered,
  not-labelled-planet and detected rates plus final label counts; the home page shows
  recovery rates by depth, period and covered-transit count.
  * **Planets (300, 600, 1200 ppm):** **43/48 (89.5%) recovered**, **46/48 (95.8%)
    detected**. By depth: 300 ppm 13/16 (81.2%), 600 ppm 15/16 (93.7%), 1200 ppm 15/16
    (93.7%). By period: 3–5 d 12/12, 5–10 d 9/12 (75.0%), 10–20 d 12/12, 20–40 d 10/12
    (83.3%). By covered-transit count: 1–4 10/12 (83.3%), 5–9 12/12, 10–19 9/12
    (75.0%), 20+ 12/12. Label mix: 43 `planet_candidate`, 3 `inconsistent_signal` and
    2 `weak_signal`. The two weak cases are 300 ppm, 4-transit injections at 20–40 d on
    OSO-160 and OSO-153 with event depth SNR about 6.3 (below the 7.5 threshold; 4 and
    3 transits detected). The three inconsistent cases are all on OSO-153 in the 5–10 d
    bin at 300/600/1200 ppm; they carry the hard `sector_inconsistent` flag (OSO-153 has
    the fewest cadences, 55,737, and the largest flat scatter, 441 ppm).
  * **Binary false positives (3000, 6000, 12000 ppm):** **101/144 (70.1%) recovered** as
    `eclipsing_binary_candidate`, **118/144 (81.9%) not labelled planet**; all 144 were
    detected. Channels: secondary eclipse at phase 0.5 with 30% of the primary depth
    48/48 (100%); odd/even alternating depths 100%/55% 31/48 (64.5%; 10/10/11 by depth,
    with 17 `inconsistent_signal` where depth-coherence rules fail, 6/6/5 by depth);
    V-shaped eclipses (flat fraction 0.02) 22/48 (45.8%; 16/16 planet candidates at
    3000 ppm, 10 planet candidates and 6 binaries at 6000 ppm, 16/16 binaries at
    12000 ppm). Shallow V-shapes stay planet candidates because the hard V-shape rule
    requires a fitted event mean depth > 0.3% (3000 ppm). By depth: 3000 ppm 26/48
    (54.1%), 6000 ppm 32/48 (66.6%), 12000 ppm 43/48 (89.5%). By period: 3–5 d 32/36
    (88.8%), 5–10 d 28/36 (77.7%), 10–20 d 25/36 (69.4%), 20–40 d 16/36 (44.4%). By
    covered-transit count: 1–4 16/36 (44.4%), 5–9 25/36 (69.4%), 10–19 28/36 (77.7%),
    20+ 32/36 (88.8%). Label mix: 101 `eclipsing_binary_candidate`, 17
    `inconsistent_signal`, 26 `planet_candidate`.
  * **Blend false positives (3000, 6000, 12000, 24000 ppm):** diluted dips with an
    in-transit photocenter shift equal to observed depth × 3.0 px (a neighbour 63″ from
    the target; light-curve centroid channel, with no Gaia neighbour metadata).
    **30/64 (46.8%) recovered** as `blend_candidate`, **32/64 (50.0%) not labelled
    planet**; all 64 were detected. By depth: 3000 ppm 0/16, 6000 ppm 0/16, 12000 ppm
    16/16 (100%), 24000 ppm 14/16 (87.5%); the two non-blend 24000 ppm cases are
    labelled `eclipsing_binary_candidate` first (one with odd/even mismatch, one with
    oversized implied radius; both also carry `centroid_shift`). At 3000 and 6000 ppm
    the injected shift is 0.009 px and 0.018 px, below the 0.02 px hard centroid
    threshold, so all 32 are labelled `planet_candidate`; separate Gaia-neighbour and
    variability checks are not part of this light-curve centroid injection. By period:
    3–5 d 7/16, 5–10 d 7/16, 10–20 d 8/16, 20–40 d 8/16 (43.7–50.0%). By covered-transit
    count: 1–4 8/16, 5–9 8/16, 10–19 7/16, 20+ 7/16. Label mix: 30 `blend_candidate`,
    32 `planet_candidate`, 2 `eclipsing_binary_candidate`. The old centroid rates are
    kept for comparison; the second blend channel below reports its own numbers next
    to them on the same 64 cases.
  * **Blend second channel — pixel-level difference image (same 64 injected cases):**
    real SPOC 2-minute TPF pixels from Sector 108 (one sector per star; 4 TPF files,
    12,140–14,403 cadences per star). For each case, the out-of-transit median image
    (10th-percentile background subtracted) is normalised to unit aperture flux as the
    target PSF; a copy shifted by 3.0 px along (0.8, 0.6) is normalised to unit aperture
    flux as the neighbour PSF. The periodic dimming is added to the real TPF pixels as
    signal × F_target × neighbour PSF (no extra neighbour photon noise). Per-transit
    local difference images use the same per-pixel linear time + POS_CORR1/2 detrending
    as the candidate pixel check (§4c); transits are stacked in a transit-count-weighted
    mean. The flux-weighted centroid of positive difference-image pixels in the interior
    stamp gives the dimming location relative to the out-of-transit target centroid;
    formal per-pixel variance propagation (ignoring pixel covariance) gives depth and
    offset errors. A case is recovered off-target when aperture depth SNR ≥ 3, offset
    ≥ 1.0 px and offset SNR ≥ 3 (depth SNR < 3 is inconclusive). **64/64 (100.0%)
    recovered off-target, next to 30/64 (46.8%, truncated) for the light-curve centroid
    channel on the same 64 cases**; 34 were recovered by the pixel channel only. By
    depth (pixel / centroid): 3000 ppm 16/16 vs 0/16; 6000 ppm 16/16 vs 0/16; 12000 ppm
    16/16 vs 16/16; 24000 ppm 16/16 vs 14/16. On-target planet controls (unshifted
    target PSF at 300/600/1200 ppm, same 4 stars × 4 ephemerides = 48 controls):
    **0/48 flagged off-target**, 48/48 detected at pixel level (maximum offset
    0.413 px; minimum depth SNR 5.3). Percentages in this new channel are truncated,
    never rounded up. This is a small single-sector subset with a synthetic neighbour
    PSF (no extra neighbour photon noise), separate from the candidate pixel screen
    (§4c); a 64/64 result here does not confirm any candidate or guarantee recovery on
    real blends.
  * **Blind period-discovery subset (12 cases, 600 ppm):** 4 stars × period bins 3–5,
    5–10 and 10–20 d at 600 ppm (12 cases). Each injected multi-year curve is searched
    blindly with the survey follow-up BLS grid (0.5–20 d, 3 durations, frequency factor
    2, oversampling 5) on the 54-day Sector 108/109 baseline; the top peak ranked by BLS
    power is then refined with the extended-baseline local BLS on the full stitched
    multi-year curve without using the injected period. Recovery means the selected
    refined period is within 2% of the injected period at depth SNR ≥ 7.5.
    **12/12 (100.0%) recovered within 2%** (4/4 in each period bin; maximum relative
    period error 0.3612%), next to **known-ephemeris label recovery 11/12 (91.6%,
    truncated)** on the same cases (3–5 d 4/4, 5–10 d 3/4, 10–20 d 4/4; the one label miss,
    OSO-153 5–10 d, is still recovered in period, so 1 case is blind-only and 11 are both).
    The 20–40 d bin is excluded from this 54-day subset because the 54-day baseline
    cannot cover two transits above about 27 d; it is covered by the coarse global
    multi-year grid below, while a full-resolution factor-2 multi-year grid is not run.
    Labels are not rerun in this subset; the known-ephemeris column is label recovery
    from the 256-case block. Runtime 101.7 s.
  * **Full multi-year global blind BLS (16 cases, 600 ppm, 0.5–40 d):** the same 4 stars
    × all four period bins including 20–40 d at 600 ppm (16 cases, no period-bin
    exclusion). Each injected multi-year curve is flattened per sector and binned to
    30-minute flux averages (4,365 search points per case), then searched blindly over
    0.5–40 d with one fixed 0.15-day duration, frequency factor 200 and oversampling 5
    (294,812–566,859 trial periods per case depending on the star's baseline; 7,805,964
    trials across the 16 cases). The top BLS power peak is refined on the full 2-minute
    flattened multi-year curve with the extended-baseline local BLS without using the
    injected period. Recovery means the selected refined period is within 2% of the
    injected period at depth SNR ≥ 7.5. **16/16 (100.0%) recovered within 2%** (4/4 in
    each bin, including **20–40 d 4/4**; maximum relative period error 0.1297%; refined
    SNR min/median/max 14.21/27.59/62.28), next to **12/12 (100.0%) on the same 12 cases
    in 3–20 d**, equal to the earlier 54-day blind subset's 12/12 (100.0%). Runtime
    232.2 s for the 16-case block. Limits: the factor-200 grid is about 100× coarser in
    frequency than the survey factor-2 autoperiod grid; a full-resolution factor-2
    0.5–40 d grid would need about 104 million periods per case (16.2 million for 3–40 d
    and 1.3 million for 20–40 d) and is not run. The search uses 30-minute bins instead
    of the 2-minute search curve, one fixed duration instead of the eight survey
    durations, only 600 ppm injections, only 4 quiet stars with sparse sector coverage,
    and refines only the top power peak; labels are not rerun, and other stars, periods
    below 0.5 d and periods above 40 d are not tested.
  * **Blend pixel noisy repeat, offset-SNR and null calibration:** the same 64 blend
    cases and 48 on-target controls as the idealized channel, but each injection adds
    independent Gaussian shot noise to the injected PSF component with
    `sigma_rate = sqrt(|signal × F_target × PSF| / timedel_s)` per pixel and cadence
    (timedel from the TPF header, 120 s; base seed 20261230 with per-case offsets: blend cases
    20261230 + index, controls 20261230 + 100000 + index); the base real TPF keeps its
    own target and background noise. The neighbour is still a shifted target PSF, not a
    real neighbour star, and formal errors still ignore pixel covariance. **Noisy repeat:
    64/64 (100.0%) recovered off-target** (16/16 at each depth), identical to the idealized
    rate; **0/48 on-target controls flagged off-target**, 48/48 detected at pixel level
    (maximum offset 0.413 px; minimum depth SNR 5.3); runtime 2.2 s. Offset-SNR
    calibration against nominal 3 px: off-target median offset 2.8565 px (bias −0.1435 px),
    median formal offset error 0.003 px, offset SNR median 867.0 (min 109.5, max 3663.7),
    pull median −44, and **pull within 2σ 0/64 (0.0%)** for both idealized and noisy cases;
    on-target median offset 0.129/0.130 px (max 0.413), median formal error 0.0565 px,
    offset SNR median 2.05/2.10 (max 5.2), pull within 2σ 23/48 (47.9%, truncated). Formal
    per-pixel variance ignores pixel covariance, so offset SNR is a noise-scale
    significance, not an absolute error calibration. Null calibration uses 16 unmodified
    real TPF trials (4 stars × 4 ephemerides, no injection) with the same thresholds:
    **0/16 flagged off-target**, 0/16 with |depth SNR| ≥ 3, depth SNR min/median/max
    −2.5/−0.2/1.2, offset SNR median 1.2 and max 2.6, all 16 inconclusive. The null trials
    cover only fixed ephemerides on quiet stars; they do not measure a full period-search
    false-alarm rate and do not confirm any candidate.
  * **Blend pixel real-neighbour repeat:** the same 64 blend cases and 48 controls, but
    each cadence and pixel adds a continuous neighbouring source PSF at 2× the target
    aperture flux with its own out-of-transit flux and independent Gaussian shot noise
    (`variance_rate = |component| / timedel_s` per pixel and cadence; seed base 20261230
    plus 200000 for blend cases and plus 300000 for controls). Because the added source
    also raises the out-of-transit aperture flux, the neighbour dims by the injected depth
    × (1 + flux ratio) / flux ratio so the total aperture fractional dip equals the
    injected depth (3/2 × depth for the ×2 blend source, 2 × depth for flux-ratio-1
    controls); base TPF pixels keep their own target and background noise. On-target
    controls add the unshifted target PSF at flux ratio 1 with its own flux and shot
    noise. **64/64
    (100.0%) recovered off-target** (16/16 at each depth; mean difference-image depths
    about 95% of label: 2843/5696/11395/22789 ppm for 3000/6000/12000/24000 ppm),
    **0/48 controls flagged off-target**, 48/48 detected at pixel level (maximum offset
    0.256 px; minimum depth SNR 9.2); runtime 7.4 s. Limits: the neighbour PSF is still a shifted target PSF,
    not a measured neighbour PSF; the flux ratio 2 is assumed; all cases use one Sector
    108 TPF per star; formal errors ignore pixel covariance; labels are unchanged and
    this does not confirm any candidate.
  * **Full-grid null period-search calibration (unmodified curves, no injection):** two
    real BLS searches on unmodified cached curves. (a) Survey single-sector grid: all 48
    cached sectors of the 11 `weak_signal` stars (13 distinct sectors), searched with the
    survey grid (0.5–13 d, 8 durations 0.03–0.30 d, frequency factor 2, oversampling 5,
    top peak locally refined on a fine period grid at fixed duration like the first-pass
    search; 15,058–105,499 trial periods per curve, 1,205,720 trials total). The top BLS peak per
    curve is kept regardless of threshold; the false-alarm rate at a threshold is the
    fraction of curves whose top peak depth SNR is at least that threshold. Top depth SNR
    min/median/max 4.56/6.125/13.8; false-alarm rates: **6.5 20/48 (41.6%, truncated),
    7.0 17/48 (35.4%), 7.5 11/48 (22.9%), 8.0 8/48 (16.6%), 10.0 5/48 (10.4%)**; runtime
    178.9 s. (b) Coarse multi-year 0.5–40 d grid: the 4 unmodified quiet multi-year curves
    on the same grid as the global blind subset (30-minute bins, one 0.15-day duration,
    frequency factor 200, oversampling 5, 1,951,491 trials total, no local refinement):
    top SNR min/median/max 5.55/6.30/8.52; rates **6.5 2/4 (50.0%), 7.0 1/4 (25.0%),
    7.5 1/4 (25.0%), 8.0 1/4 (25.0%), 10.0 0/4 (0.0%)**; runtime 51.8 s; null block
    total 230.7 s. Limits: the survey grid covers only 11 weak-signal stars (48 cached
    sectors), not the full 356-star survey, and only single-sector 0.5–13 d baselines; the
    multi-year grid covers only 4 curves on the coarse factor-200, 30-minute,
    one-duration grid (top peak kept without local refinement), not the full-resolution
    factor-2 multi-year grid. The survey subset was cut to the 11 cached weak_signal
    stars because a full 356-star survey run at the measured ~4 s per curve would take
    roughly 25 minutes, above the ~10-minute stage cap; the multi-year null grid uses only
    the 4 quiet multi-year stars available to the multi-year block. Unmodified real
    curves may contain real weak astrophysical signals or variability that a period
    search cannot separate from algorithmic false alarms, so these are measured rates on
    this subset, not pure noise false-alarm rates, and they do not confirm any candidate.
  * **Binary diagnostic replay (rules and labels unchanged):** the measured stored binary
    and planet cases are replayed with alternate conditions; each drops one guard from an
    existing rule. Odd/even condition `odd_even_sigma > 3.5 and odd_even_fraction > 0.15`
    (drops the sector-coherence downgrade): **48/48 (100.0%) flagged vs 31/48 (64.5%,
    truncated) current**, catching 17/17 current misses; by depth current → diagnostic:
    3000 ppm 10/16 → 16/16, 6000 ppm 10/16 → 16/16, 12000 ppm 11/16 → 16/16; controls
    0/144 (0/96 other binary subtypes, 0/48 planet injections). V-shape condition
    `ingress_frac > 0.38` (drops the depth > 0.3% cut): **48/48 (100.0%) vs 22/48 (45.8%,
    truncated) current**, catching 26/26 current misses; by depth 3000 ppm 0/16 → 16/16,
    6000 ppm 6/16 → 16/16, 12000 ppm 16/16 → 16/16; controls 0/144 (0/96 other binary,
    0/48 planet). These are post-hoc diagnostics on this injected set, not adopted
    classifiers or confirmation rules, and they do not prove low false-flag rates on real
    variable stars.
  * The multi-year stage runs 256 main cases plus the 64-case pixel subset (idealized,
    noisy and real-neighbour), the 12-case 54-day blind subset, the 16-case coarse global
    multi-year blind subset, the full-grid null period-search calibration and the binary
    diagnostic replay in 738 s (about 12.3 minutes) in this environment: pixel channel
    re-run 12.5 s (real-neighbour block 7.4 s), 54-day blind subset 101.7 s, global blind
    subset 232.2 s, null period search 230.7 s (survey 178.9 s, coarse multi-year null
    51.8 s). The earlier full `oso validate --force` run took 14 minutes 40 seconds
    (04:37:25–04:52:05 here); after the depth-normalization and null-refinement fixes,
    only the pixel channel and null period search were rerun in place (12.5 s and
    230.7 s), not the whole validate command. Unit
    tests cover the injection profile and channels, duration law, coverage scoring, star
    selection, slice summaries, cache gating, the pixel-level difference-image helper,
    synthetic off-target/on-target controls, channel summaries, the noisy injection/noise
    model, the real-neighbour steady-flux and shot-noise model, offset-SNR and null
    calibration, blind period selection and summary, flux binning, global blind case and
    summary helpers, null threshold rows and both null grids, binary diagnostic replay
    rules and controls, an end-to-end synthetic multi-year run (including the pixel check,
    noisy and real-neighbour repeats, calibration, 54-day blind subset, global blind
    block, null period search and diagnostics), and repo-level agreement between
    `results/validation.json`, `results/summary.json` and the web copies.
* **Single-dip injection–recovery (`oso longsearch`):** box dips at 300, 600, 1200 and
  2400 ppm and durations 1.92, 4.08, 7.92 and 12 hours are injected at three valid
  sampled-time positions in each of 10 pinned real cached sectors and recovered with the same
  single-event search. A sensitivity pass tests five detrending-window and aperture
  alternatives on the same grid and rejects all five because background counts rose or
  300–1200 ppm recovery fell (baseline kept). Rates across all durations are 2/120 (1.6%), 16/120 (13.3%),
  53/120 (44.1%) and 70/120 (58.3%) (clean 1, 12, 47 and 65; 25 background coincidences
  excluded; 53 background sites counted before detection cuts); details are in
  `results/longsearch.json` and §4d. Shallow single dips are largely missed.
* **Alias and harmonic search checks (`oso aliassearch`):** unit tests verify the family
  construction (ratios, window aliases, bounds, de-duplication), phase-coherent variability
  on a synthetic 2.5-day sinusoid (recovered with power > 0.5, explained > 0.9 and phase
  scatter < 12°), its rejection of white noise and of a signal whose phase flips between
  sectors, the two-sector harmonic phase metrics, every consistency cut, the off-phase
  scan (a 30% secondary at phase 0.5 is allowed and recorded; a 40% dip at phase 0.3
  rejects; phases 0.08 and 0.92 are scanned and reject; a significant dip below 15% of
  the primary is ignored; a 0.25 P duration is flagged unverifiable; at 0.19 P the
  secondary alone is still checked), the capture fraction at primary/secondary phase, and
  an end-to-end synthetic
  light curve whose true 10-day transits were stored at half the period: the search
  resolves the 2× harmonic alias (9/9 detections, depth SNR 116, 100% original-dip
  capture). On the real data the 54-day survey period of OSO-045 (4.0136 d) is recovered
  at 4.0194 d, and no real alias or harmonic period passes the strict cuts (12 resolved
  as coherent variability, 0 as a consistent period, 17 unresolved; §4e).
* **Follow-up dossier checks (`oso dossier`):** unit tests verify the stellar-mass and
  RV semi-amplitude formulas (1 M♃ at 1 yr around 1 M☉ gives 28.43 m/s; linear scaling
  in companion mass), the epoch formula, the visibility cuts on synthetic and real
  candidates (listed transits lie in the window, at least one site reaches altitude
  ≥ 30° with Sun altitude ≤ −12°, times are sorted, the first OSO-001 transit matches
  t0 + 173 P to within 1.5 s, an empty window returns no transits, a short-period star
  lists at most the cap, invalid coordinates or periods raise errors), the imaging
  findings and work text (high RUWE, bright neighbours inside the pixel, VSX neighbours,
  centroid warning, pixel verdict, missing stellar mass, missing ephemeris), notes
  honesty, and an end-to-end CLI run in temporary directories (`--limit N` writes only
  the debug file, a full run writes identical results and web copies, invalid `--start`
  and missing inputs exit cleanly). Repo-level tests check that `results/dossiers.json`
  equals the web copy, contains all six planet candidates, satisfies the visibility
  criteria and count agreements, reproduces masses, K values and epoch counts, matches
  the fixed snapshot dates (OSO-001 2027-01-01 13:16:14 UTC; OSO-005's next predicted
  transit is not observable), and states the limits honestly (§4f).

## 7. Reproduce

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m oso prepare    # selection and catalogues (network)
.venv/bin/python -m oso survey     # BLS + Lomb-Scargle over the sample (network, resumable)
.venv/bin/python -m oso validate   # positive control + single-sector and multi-year injection-recovery (~6 min)
.venv/bin/python -m oso vet        # full follow-up of flagged stars (network, resumable)
.venv/bin/python -m oso extend     # re-vet flagged stars on all other public TESS sectors
.venv/bin/python -m oso report     # results/ and web/public/data/
.venv/bin/python -m oso pixel      # TPF difference-image check for planet candidates (cached after first run)
.venv/bin/python -m oso longsearch # single-transit and long-period search over all cached sectors (no network)
.venv/bin/python -m oso pixel-event # single-event pixel check for both single-transit candidates (uses the TPF cache)
.venv/bin/python -m oso eventviewer # interactive viewer payloads for ranked single-transit candidates
.venv/bin/python -m oso secondlook # repeat check, widened extended validation and lower-threshold re-search (no network; also writes review_queue.json)
.venv/bin/python -m oso reviewqueue --csv results/review_queue.csv # rebuild guarded review queue and CSV export
.venv/bin/python -m oso aliassearch # global period-alias and harmonic search for inconsistent signals (no network)
.venv/bin/python -m oso dossier --start 2026-12-30T00:00:00Z # follow-up dossiers for planet candidates (no network)
.venv/bin/python -m oso changes            # hashes of every payload and what changed since last snapshot
.venv/bin/python -m oso manifest --write  # rebuild results/ and dashboard provenance manifest
.venv/bin/python -m oso integrity          # CI integrity checks: draw, pair/history, manifest, export claims
.venv/bin/python -m oso tpf-checksums --verify # verify every cache sidecar
.venv/bin/python -m oso cache-clean --json # remove only our own leftover temp files
.venv/bin/python -m oso rollback secondlook.json # roll one payload pair back one version, keeping run history in step
# local review triage state/export (browser triage uses localStorage; CLI uses an optional state file)
.venv/bin/python -m oso triage --key <queue-key> --status follow_up --note "Check neighbours" --export-json results/review_triage.json --export-csv results/review_triage.csv
cd web && npm install && npm run build && npm run start
# with the server running, in another shell: npm run test:phone && npm run test:viewer
```

The pipeline caches downloads, processed light curves, Gaia lookups, survey results,
vetting results and TESS target pixel files under `data/cache/`. Target pixel files
are kept in `data/cache/pixel/raw/<SPOC name>-s_tp.fits` (original SPOC names); a
second `oso pixel` run reads them with no network access, and the results log
`tpfs_from_cache`, `tpfs_downloaded` and `tpfs_cached_total` in the `cache` block.
Re-running `vet` without `--force` reuses successful cached targets; delete
`data/cache/vet/` to recompute everything. `oso pixel` writes `results/pixel_check.json`
and copies it to `web/public/data/`; without `--force` it merges new candidates into
an existing file, and `--id OSO-001` restricts the run to one candidate. `oso pixel-event`
reads the unmatched single-transit candidates from `results/longsearch.json`, runs the
same TPF difference-image code at their event epochs (reading the cached Sector 32 TPF
for OSO-045, downloading only if missing), and writes `results/single_event_pixel.json`
plus the web copy; `--id OSO-045` restricts the run and `--force` replaces rather than
merges the file.
It has no debug-limit mode; all selected records are written to the canonical files.
`oso longsearch`
reads the cached sectors in `data/cache/proc/` (no network), writes
`results/longsearch.json` and copies it to `web/public/data/`; `--force` recomputes,
`--limit N` restricts the run to the first N vetted stars and writes only
`results/longsearch.limitN.json`; `--skip-validation` skips the single-dip injection test;
a cached file without validation is not reused when validation is requested. The full run
takes about 15.5 minutes on one CPU core in this round
(`scope.search_runtime_s` = 668.6 s search, about 930 s end to end with injection
validation, sensitivity pass and write). `oso eventviewer` rebuilds its payload when the
method, candidate evidence fingerprints, scores or pixel results change (checked with an
`input_signature`), and `oso all` also runs `pixel-event` and `eventviewer`.
`oso aliassearch` also reads the cached sectors in `data/cache/proc/` (no network), writes
`results/aliassearch.json` and copies it to `web/public/data/`; `--force` recomputes,
`--limit N` restricts the run to the first N inconsistent signals and writes only
`results/aliassearch.limitN.json`, and a cached file is reused without `--force` only
when its method string, settings and ordered star IDs match (the web copy is restored
from the cache if missing or stale). The full alias search took 183 s with 4 workers
(3,458 candidate periods). `oso dossier` reads only the stored vetted records and pixel
check (no network), always recomputes, writes `results/dossiers.json` and copies it to
`web/public/data/dossiers.json` in about 4 s; `--start <ISO UTC>` sets the planning start
(default: current time), and `--limit N` writes only `results/dossiers.limitN.json`.
The committed snapshot was generated with `--start 2026-12-30T00:00:00Z`. `oso validate`
writes `results/validation.json`; without `--force` a cached file is reused only when the
positive-control, single-sector injection and all three multi-year injection blocks have
cases, and the pixel real-neighbour repeat, global blind subset, full-grid null period
search and binary diagnostics are present; `--force` recomputes. The multi-year stage
took 738 s here (256 light-curve cases, the 64-case pixel channel re-run in 12.5 s, the
54-day blind subset in 101.7 s, the 16-case coarse global blind subset in 232.2 s, the
null period search in 230.7 s and the binary diagnostic replay). The earlier full
`oso validate --force` run took 14 minutes 40 seconds; after the depth-normalization
and null-refinement fixes only the pixel channel and null period search were rerun in
place, not the whole validate command. It reuses a cached file only when those blocks
are present.

## 8. Known limitations

* The canonical `review_queue.json` still has 0 single-transit candidates (all 10 entries are common-mode suspects with pixel verdict `not_applicable`). The canonical survey already has two ranked single-transit candidates with real cached TPFs: OSO-045 (Sector 32, `on_target`) and OSO-273 (Sector 108, `off_target`). The offline cached-TPF end-to-end test uses the unmodified real OSO-045 Sector 32 TPF stored in `tests/fixtures/tpf/` (SHA-256 `0c762519d64508459d021b65428bfadf2ebd70edb13b8579ca8497249cdb1607`), and the served candidate-detail fixture in `web/public/fixtures/single_transit/` is derived from real canonical OSO-045 records and marked non-canonical; neither is a new detection or a queue entry. The synthetic 80-control FITS test remains the fallback. Evidence needed to remove the review-queue caveat: a real new lower-threshold dip in `secondlook.json` that passes validation and is classified `single_transit_candidate`, so `review_queue.json` contains it and the canonical detail page can be tested without a fixture.
* **Cached TPF and light-curve checksums (hardened).** Every cached TPF has a `.fits.sha256` sidecar and every cached processed light curve has a `.npz.sha256` sidecar. A missing sidecar is created once on read through the shared unique-temp-file writer, a mismatch fails without a network fallback, a read-only cache with no sidecar fails without writing, and `oso tpf-checksums --verify` (also run from the Node prebuild guard and the CI workflow) verifies both caches, passes on a good cache, fails on a missing or wrong sidecar and skips cleanly when a cache directory is absent. Multi-process writes and crash-window recovery are covered on the TPF cache, and processed light-curve corrupt-cache reads fail without downloading a replacement. The OTSIS Actions workflow is valid but the GitHub account is locked for a billing issue, which only the owner can clear in Settings → Billing and plans.
* **45.9 MB real TPF fixture storage.** `tests/fixtures/tpf/tess2020324010417-s0032-0000000078055898-0200-s_tp.fits` is 45,889,920 bytes and is stored as a normal Git blob, not in Git LFS. Every full clone therefore carries this blob (the Git object is stored and transferred once, about 45.9 MB before Git compression, plus its small `.sha256` sidecar). The three options are: keep the normal blob (simplest, no extra tooling, permanent clone cost); move it to Git LFS (smaller default clone, but adds LFS client, storage, bandwidth and CI requirements); or replace it with a smaller real SPOC TPF (lower clone cost, but the cached-path result and provenance must be re-proved on the new file). Recommendation: keep the normal blob for now because this repository is small and the fixture is one immutable public archive file; do not move it to Git LFS this round. Revisit if the repository or the real-TPF fixture set grows.
* Only 2-minute SPOC light curves were used: Sectors 108 and 109 for the full sample of
  356 stars, plus every other public SPOC 2-minute sector (1–107) for the 163 flagged
  stars. Full-frame image (QLP) light curves, 20-second/200-second cadences and Kepler/K2
  data were not used. The dedicated single-transit search (§4d) covers all 1,185 cached
  sectors of all 356 survey stars (163 flagged plus 193 unflagged with Sectors 108–109
  downloaded and searched; the unflagged stars have no stored ephemerides), but its
  injection–recovery is low: 1.6% at 300 ppm, 13.3% at 600 ppm, 44.1%
  at 1200 ppm and 58.3% at 2400 ppm for single dips of 1.9–12 hours in real sectors whose
  median noise is about 1000 ppm per 2-minute cadence (25 background coincidences were
  excluded, 53 background sites were counted before detection cuts, and real centroids
  used for the clean rate). Individual transits of OSO-001
  (724 ppm) are below its per-event threshold and are found only by the stacked periodic
  pipeline; shallow single transits are still missed. The long-period pairing found no
  candidate: the two pairs that pass the cuts are both on known objects (OSO-118 pair-only
  and OSO-122 supported by one extra epoch) and neither is a new candidate. Eleven flagged stars have
  no public SPOC 2-minute data outside Sectors 108–109 and keep their 54-day result. (The separate 2025–2026
  confirmed-planet catalogue page lists confirmed planets with discovery year 2025 or
  2026 from the NASA Exoplanet Archive; it is not part of this survey.)
* TESS sectors are separated by gaps. A long-baseline check only covers predicted
  transits that fall inside observed sectors, and the extended-baseline stage refines
  periods only within ±1.5% in frequency of each 54-day candidate period. The global
  period-alias and harmonic search (§4e) tests 3,458 wider alias, harmonic and
  window-alias periods, but only for the 29 stars labelled `inconsistent_signal`; it does
  not re-search the other 134 flagged stars or stars with other labels, and a true period
  outside its finite family (eight ratios, four window periods, two multipliers) or a
  variability period outside 0.05–30 days would be missed.
* For the 29 inconsistent signals, §4e resolves 12 as coherent periodic stellar
  variability (including OSO-045 / TIC 78055898 at 4.0194 d; its 12.9936 d transit
  ephemeris is not supported) and leaves 17 unresolved (neither coherent variability that
  passes every cut nor a consistent alias/harmonic dip period). No consistent new period
  was found. The outcome is diagnostic: labels stay `inconsistent_signal`, the physical
  cause of the variability is not identified (spots, pulsation or a close binary can all
  produce smooth variability). The variability cuts were tested on synthetic sinusoids
  and white noise, not on injected signals in real sectors. The search relies on
  10-minute binned residuals, a finite phase scan of at most 241 phases (from 2.5
  durations after the primary to 2.5 durations before it, skipping 1.5 durations around
  phase 0.5; thresholds SNR ≥ 5 and depth ≥ 15% of the primary; durations ≥ 0.2 P fail as
  `off_phase_unverifiable` because no independent phase remains), and no injection-recovery
  test of aliases on real sectors — only the synthetic harmonic alias control in §6.
* The main 256-case multi-year injection stage injects known ephemerides into real
  four-sector light curves and measures the extended-baseline vetting and classification
  path; it does not rerun period discovery. A separate 12-case blind subset at 600 ppm in
  the 3–5, 5–10 and 10–20 d bins does run blind discovery (54-day BLS then multi-year
  local refinement): 12/12 periods recovered within 2% (maximum relative error 0.3612%),
  next to 11/12 (91.6%, truncated) known-ephemeris label recovery on the same cases. That
  54-day subset checks period recovery only, does not rerun labels, and excludes the
  20–40 d bin because the 54-day baseline cannot cover two transits above about 27 d. A
  separate 16-case coarse full multi-year global BLS grid covers 0.5–40 d including
  20–40 d: **16/16 (100.0%) recovered within 2%** (4/4 in every bin, including 20–40 d
  4/4; maximum relative period error 0.1297%; 7,805,964 trial periods; runtime 232.2 s),
  and on the same 12 cases in 3–20 d it recovers 12/12 (100.0%), equal to the 54-day
  subset's 12/12. That global grid uses 30-minute bins, one fixed 0.15-day duration,
  frequency factor 200 (about 100× coarser than the survey factor-2 grid), top-peak-only
  refinement, only 600 ppm injections and the same four quiet stars; a full-resolution
  factor-2 multi-year global BLS grid (about 104 million trial periods per case over
  0.5–40 d) is not run, and labels are not rerun. The four stars have sparse sector
  coverage (101.7–105.1 d of data in four sectors across 5.8–8.0 yr, with multi-year gaps)
  and periods 3.7–29.7 d; completeness at shorter or longer periods, other stars or denser
  cadences is not measured. The full-grid null period search checks 48 unmodified
  weak-signal single-sector curves (0.5–13 d, survey factor-2 grid) and only 4 unmodified
  curves on the coarse 0.5–40 d global grid; it is not the full 356-star survey, covers no
  full-resolution factor-2 multi-year null grid, and cannot separate real weak
  astrophysical signals or variability from algorithmic false alarms. Planet
  recovery is 43/48 and two misses are below threshold at 300 ppm with four transits
  (SNR ≈ 6.3), while three planet injections on OSO-153 fail the sector-consistency rule
  (hard `sector_inconsistent`). Binary false-positive recovery is incomplete: shallow
  V-shapes (3000 ppm and 10/16 at 6000 ppm) stay planet candidates because the hard
  V-shape rule needs fitted mean depth > 0.3%, and odd/even cases can become
  `inconsistent_signal` when depth coherence fails, so the overall binary rejection rate
  (81.9% not labelled planet) exceeds the eclipsing-binary labelling rate (70.1%).
* The light-curve blend injection tests only the centroid channel: no Gaia neighbour
  metadata is injected, and a blend is labelled `blend_candidate` only when the fitted
  centroid shift exceeds 0.02 px at > 4σ (or another blend rule fires). At 3000 and
  6000 ppm the injected shifts (0.009 and 0.018 px) are below that hard threshold, so all
  32 shallow blends are labelled planet candidates in the light-curve centroid channel;
  real candidates depend on the separate Gaia-neighbour, variability and pixel-level
  candidate checks (§4c, §4f) to catch such blends. At 24000 ppm two cases are
  classified as eclipsing binaries before the blend rule.   The new pixel-level
  difference-image channel on the same 64 cases (Sector 108, one TPF per star) recovers
  64/64 off-target and flags 0/48 on-target planet controls; the noisy repeat (shot
  noise added only to the injected component, base seed 20261230 with per-case offsets)
  also gives 64/64 with 0/48 controls flagged; and the real-neighbour repeat (continuous
  source PSF at 2× target aperture flux with its own out-of-transit flux and shot noise,
  controls at flux ratio 1, base seed 20261230 + 200000/300000 + index, runtime 7.4 s)
  gives 64/64 off-target with 0/48 controls flagged and 48/48 detected (maximum offset
  0.256 px; minimum depth SNR 9.2). The added source
  dims by depth × (1 + flux ratio) / flux ratio so the total aperture fractional dip
  equals the labeled depth (3/2 × depth for blends, 2 × depth for controls); measured
  difference-image blend depths average about 95% of the label (2843/5696/11395/22789 ppm
  for 3000/6000/12000/24000 ppm). All three are still single-sector synthetic-neighbour
  tests: the neighbour PSF is a shifted target PSF with no measured neighbour PSF, the
  real-neighbour flux ratio is assumed, and real blends at other separations, flux ratios
  or sectors are not measured. Offset-SNR
  calibration against nominal 3 px gives off-target median offset 2.8565 px (bias
  −0.1435 px) and offset SNR median 867.0 but pull within 2σ 0/64 for idealized and noisy
  cases; formal errors ignore pixel covariance, so offset SNR is not an absolute error
  calibration. Null calibration (16 fixed ephemerides, no injection) flags 0/16
  off-target and 0/16 at |depth SNR| ≥ 3, covers only quiet stars and fixed ephemerides,
  and does not prove a period-search false-alarm rate or confirm candidates. The separate
  full-grid null period search runs the real search on unmodified curves (48 weak-signal
  single-sector curves, 0.5–13 d factor-2 grid with top-peak refinement: top SNR 4.56–13.8
  with false-alarm rates 41.6% at 6.5, 35.4% at 7.0, 22.9% at 7.5, 16.6% at 8.0 and
  10.4% at 10.0, truncated; 4 coarse multi-year curves: top SNR 5.55–8.52 with rates 50.0%
  at 6.5, 25.0% at 7.0–8.0 and 0.0% at 10.0): it covers only those subsets, and unmodified weak-signal curves may
  contain real astrophysical signals or variability that cannot be separated from
  algorithmic false alarms, so it is not a pure-noise rate and does not confirm candidates.
  The survey subset was cut to the 11 cached weak_signal stars because a full 356-star
  survey at the measured ~4 s per curve would take roughly 25 minutes, above the
  ~10-minute stage cap; the coarse multi-year null grid uses only the 4 quiet multi-year
  stars available to the multi-year block. The candidate pixel screen (§4c) covers only
  planet candidates and does not change labels.
* Binary diagnostic replay is post-hoc on the injected set: odd/even flags 48/48 vs 31/48
  current and V-shape flags 48/48 vs 22/48 current, with 0/144 injected controls flagged
  by either. The alternate conditions are not adopted classifiers or confirmation rules,
  labels are unchanged, and these controls do not prove low false-flag rates on real
  variable stars.
* Eclipsing-binary and planet labels on the extended baseline use the same thresholds as
  the 54-day survey; when depths change between epochs or sectors, the label is kept
  only at low confidence (binary) or downgraded to `inconsistent_signal`. The same
  coherence rules are applied to the 11 stars without extra sectors, so four old
  strong-binary confidences there are now capped at low.
* PDCSAP depths are crowding-corrected, but implied radii assume the transit is on the
  target and use the TIC stellar radius; unresolved companions can bias both.
* The trapezoid fit and odd/even test have limited power for low-SNR or two-transit
  signals, which is why those candidates are capped at low confidence.
* The secondary-eclipse phase scan tests up to 71 phases, none closer than 2.5
  durations to the primary eclipse, so very short-period systems with boxes that are
  wide compared with the orbit have no secondary scan at all; only dips that are both
  deep and highly significant are treated as hard eclipsing-binary evidence.
* Catalogue lookups can fail transiently. Missing catalogue data lowers the chance of
  flagging a known object, so each candidate page lists every check that was tried.
* The pixel-level check (§4c) is a first-pass localisation screen based on SPOC
  2-minute TPFs for the planet candidates, plus the separate single-event checks of
  OSO-273 and OSO-045 in §4d (`oso pixel-event`, exported to
  `results/single_event_pixel.json`): it
  fits the target PSF plus
  gradients to a local difference image, uses first-order centroid offsets (which
  over-shoot for offsets near a pixel), calibrates errors from at most 400 control
  epochs or the scatter of a few transits, and depends on data coverage. It fits
  only `QUALITY == 0` cadences with finite flux and pointing; manual-exclude rows
  (quality bit 8) have no pointing solution, and a test recovery of them biased
  the amplitude and inflated the errors, so they are counted but not used. OSO-001
  uses 273 of 396 expected in-transit cadences (68.9%): 76 are lost to real data
  gaps and 47 are manual exclude, and none were recovered. Expected counts use the
  integer number of 2-minute cadence slots in the window, with at most ±1 per
  transit from edge sampling (OSO-001 is exact at 132 per transit). Other
  candidates also lose cadences to gaps or fall outside a sector's TPF window. It is not a full PRF or multi-source fit, and an
  `on_target` verdict does not confirm a signal. OSO-001 is inconclusive at pixel
  level; the other five candidates are either `on_target` at the same precision or
  inconclusive. For OSO-045 the single-event fit is on target at 3,333 ± 835 ppm (4.0σ;
  offset 0.053 ± 0.082 px, 0.65σ; 61/61 cadences used) with a 20.36″ pixel scale: the
  difference image detects the dimming at just above 3σ and agrees with the target, but
  the light-curve event is marginal (SNR 7.01) and mildly V-shaped, so this remains a
  first-pass screen and does not confirm a planet. For OSO-273 the single-event pixel fit
  is `off_target`: amplitude 3,100 ± 328 ppm (9.45σ) and offset 3.69 ± 0.36 px (10.2σ;
  74.6″), using 61 of 62 expected in-transit cadences (one data gap); the light-curve
  centroid alone had offset 0.0078 px at 13.2σ and only a warning, showing that a small
  light-curve offset does not rule out an off-target source. OSO-273 is therefore a
  likely blend despite being rank #1 by the search-evidence score, and its follow-up plan
  holds radial velocity until imaging resolves the off-target source.
* The follow-up dossiers (§4f) are planning aids, not observations or confirmations.
  Transit dates assume a constant period and drift if the period is slightly off or if
  transit-timing variations exist; they should be refined with fresh observations.
  Visibility checks only target altitude ≥ 30° and Sun altitude ≤ −12° at predicted
  mid-transit from nine approximate site coordinates and ignores weather, moonlight,
  pointing limits, aperture, instrument availability and telescope time. The local
  IERS tables (no network download) apply predicted UT1 − UTC and the table-average
  polar motion outside the bundled range, a negligible altitude shift (far below 1°).
  Radial-velocity amplitudes
  assume a circular, edge-on orbit and a stellar mass from TIC log g and radius (about
  10–20% uncertainty); real precision depends on stellar activity, rotation, the
  spectrograph and cadence. The 1.5 m/s per-epoch precision, the 5σ epoch count and the
  imaging goal (Δmag ≥ 5 at 0.1–1.5″ plus wide field to 21″) are benchmarks, not
  guarantees. Imaging findings are drawn from catalogue entries and the centroid/pixel
  screens, not from new observations; a Gaia neighbour may be bound or unrelated, and
  `on_target` does not exclude a blend or confirm a planet.
* No candidate is a confirmed planet. Follow-up requires full pixel-level PRF/centroid
  analysis (the first-pass TPF screen here is not sufficient), spectroscopy and
  radial-velocity confirmation by professional astronomers.

## 9. Limits at a glance

* **Two single-transit candidates remain, and the top-ranked one is off target at pixel level:**
  OSO-273 (Sector 108, new unflagged star, SNR 13.02, local depth 1,740 ± 134 ppm)
  has a light-curve centroid warning and its single-event difference image is
  **off_target** at offset 3.69 ± 0.36 px (10.2σ; amplitude 3,100 ± 328 ppm, 9.45σ),
  so it is a likely blend and radial velocity is on hold until imaging settles it. The
  OSO-045 Sector 32 difference image gives 3,333 ± 835 ppm (4.0σ; 400 control epochs;
  formal error 355 ppm) and an offset of 0.053 ± 0.082 px (0.65σ), verdict on_target,
  using all 61 expected in-transit cadences. The light-curve candidate itself has only
  SNR 7.01, a mild V-shape warning and a super-Earth-to-sub-Neptune implied radius if on
  the target; the on_target verdict only locates the dimming within the 20.36″ pixel and
  does not confirm a planet. The earlier OSO-050 Sector 5 event is a common-mode
  suspect (three pool stars in ±0.5 days), not a single-transit candidate.
* **Shallow blends (3000-6000 ppm) fall below the 0.02 px centroid threshold:** the
  injected centroid shift is 0.009-0.018 px, so the light-curve centroid channel
  recovers 0/32 of these cases (all 32 are labelled `planet_candidate`). The
  pixel-level difference-image channel recovers 64/64 injected blend cases off-target
  on its 64-case single-sector subset; the noisy shot-noise repeat also gives 64/64; and
  the real-neighbour repeat (continuous source PSF at 2× target aperture flux with its
  own out-of-transit flux and shot noise, controls at flux ratio 1; the added source dims
  by depth × (1 + ratio) / ratio so the total aperture dip matches the label) gives 64/64
  with 0/48 on-target controls flagged off-target and 48/48 detected (maximum offset
  0.256 px; minimum depth SNR 9.2; runtime 7.4 s); measured blend depths average about
  95% of label (2843/5696/11395/22789 ppm for 3000/6000/12000/24000 ppm). Off-target
  offset is median 2.86 px against
  nominal 3.0 px (bias −0.1435 px; median formal error 0.003 px): offset SNR median 867
  but pull within 2σ 0/64, so offset SNR is not an absolute error calibration. The 16
  fixed-ephemeris null trials flag 0/16 off-target (0/16 with |depth SNR| ≥ 3) and do not
  measure a period-search false-alarm rate. The separate full-grid null period search
  gives rates against threshold on 48 unmodified weak-signal single-sector curves (0.5–13 d
  factor-2 grid: 20/48 at 6.5, 17/48 at 7.0, 11/48 at 7.5, 8/48 at 8.0, 5/48 at 10.0) and
  on 4 unmodified coarse multi-year curves (2/4 at 6.5, 1/4 at 7.0–8.0, 0/4 at 10.0); it
  is not the full 356-star survey, uses only 4 coarse factor-200 curves for multi-year
  baselines, and cannot separate real weak astrophysical signals from algorithmic false
  alarms. The survey subset was cut to cached weak_signal sectors because a full 356-star
  run at ~4 s per curve would take roughly 25 minutes, above the ~10-minute stage cap;
  the multi-year null grid uses only the 4 quiet multi-year curves available. Formal pixel errors ignore covariance; all three pixel runs are still
  synthetic-neighbour tests (shifted target PSF; the real-neighbour flux ratio is
  assumed), and none of this confirms real candidates.
* **Odd/even and V-shape recovery is low:** odd/even 31/48 (64.5%, truncated), V-shape
  22/48 (45.8%), including V-shape 0/16 at 3000 ppm and 6/16 at 6000 ppm; secondary
  eclipses recover 48/48. A post-hoc diagnostic replay (rules and labels unchanged) that
  drops the sector-coherence downgrade flags odd/even 48/48 vs 31/48 current (17/17
  misses caught), and dropping the depth > 0.3% cut flags V-shape 48/48 vs 22/48 current
  (26/26 misses caught); both flag 0/144 injected controls. These alternates are not
  adopted classifiers or confirmation rules and do not prove low false-flag rates on
  real variable stars.
* **Known ephemeris, not period discovery (limited blind subset):** the 256 main multi-year cases vet
  and classify signals at the known injected ephemeris. A separate 12-case blind subset
  at 600 ppm in the 3–5, 5–10 and 10–20 d bins runs 54-day BLS plus multi-year local
  refinement and recovers the injected period within 2% for 12/12 (100.0%), next to
  known-ephemeris label recovery 11/12 (91.6%, truncated) on the same cases. The 20–40 d
  bin is excluded from that 54-day subset, but a separate coarse 16-case full multi-year
  global BLS grid covers 0.5–40 d including 20–40 d: **16/16 (100.0%) recovered within 2%**
  (4/4 in every bin including 20–40 d 4/4; maximum relative error 0.1297%; 7,805,964 trial
  periods; runtime 232.2 s), and on the same 12 cases in 3–20 d it recovers 12/12 (100.0%),
  equal to the 54-day subset. That grid uses 30-minute bins, one fixed 0.15-day duration,
  frequency factor 200 (about 100× coarser), top-peak-only refinement, 600 ppm only and
  4 quiet stars; a full-resolution factor-2 multi-year global BLS grid is not run and
  labels are not rerun. Full-grid null period search on unmodified curves: survey grid
  0.5–13 d on 48 weak-signal single-sector curves (11 stars) gives false-alarm rates
  20/48 (41.6%, truncated) at 6.5, 17/48 (35.4%) at 7.0, 11/48 (22.9%) at 7.5, 8/48
  (16.6%) at 8.0 and 5/48 (10.4%) at 10.0; the coarse 0.5–40 d grid on only 4 unmodified
  multi-year curves gives 2/4 (50.0%) at 6.5, 1/4 (25.0%) at 7.0–8.0 and 0/4 (0.0%) at
  10.0. This is not the full 356-star survey, and unmodified weak-signal curves may
  contain real signals or variability that cannot be separated from algorithmic false
  alarms. The survey subset was cut to cached weak-signal sectors because a full
  356-star run at ~4 s per curve would take roughly 25 minutes, above the ~10-minute
  stage cap; the coarse multi-year null grid uses only the 4 quiet multi-year curves
  available.

* **Candidate evidence packet JSON (this round).** Each of the 163 candidates has one downloadable JSON packet (`results/evidence/<id>.json`, copied to `web/public/data/evidence/<id>.json`, served at `/data/evidence/<id>.json`) that gathers the stored light-curve summary (signal, shape, secondary, centroid, Keplerian, Lomb-Scargle variability and per-sector rows), pixel check result with its TPF source and SHA-256 sidecar checksum, validation stage and reasons, triage notes, archive comparison and exact inputs (target, sector, cadence, file names, commit), marks missing values as missing, never computes a new verdict, never lowers a threshold and never writes a confirmation flag; it cannot prove a planet, cannot replace a pixel-level or follow-up judgement, and cannot make missing evidence exist; untested: 156 of 163 candidates currently have no stored pixel check, no server-side triage state file exists, checksums are read from existing `.sha256` sidecars without rehashing the TPF bytes, and extra-sector survey file names remain unresolved where only the processed cache name exists.
* **Readable evidence pages (this round).** Every candidate has a readable page at `/candidates/<id>/evidence` (`web/app/candidates/[id]/evidence/page.tsx`) with the same stored values, missing markers, guard text, schema link and JSON download, plus links from the candidate page; it cannot prove a planet, compute a verdict or supply values absent from the packet, and it only renders what the stored JSON contains; untested: only Chromium at 390 px in the phone test, not other browsers or screen readers.
* **Evidence packet schema and validators (this round).** The strict JSON Schema at `docs/evidence_packet.schema.json` (identical copies at `web/lib/evidence_packet.schema.json` and served at `/data/evidence_packet.schema.json`) with Python (`oso/evidence.py`) and TypeScript (`web/lib/evidence.ts`) schema-driven validators plus export/import round-trip checks defines required fields, rejects unknown fields at every level, and keeps `planet_confirmation` fixed to `false`; it cannot prove that the stored values are scientifically correct or that the packets were generated from unaltered payloads, only that their shape and guard fields match the schema; untested: full third-party JSON Schema draft 2020-12 conformance (only the keywords used by this schema are implemented) and validator behaviour against hostile huge or deeply nested documents.
* **"What would qualify" candidate panel (this round).** The panel on every candidate page (`web/components/WhatWouldQualify.tsx`) states the documented rule (a real new lower-threshold dip in `secondlook.json` that passes validation and is classified `single_transit_candidate`, so `review_queue.json` contains it), shows stored counts from `review_queue.json` and `secondlook.json` and how the two ranked `longsearch.json` candidates fall short, links a row only when that candidate has an evidence page, says plainly that this is a description of the rule and not a promise, and is omitted when required rule data is missing; it cannot prove that a candidate qualifies, predict a future review result or change the canonical queue; untested: no canonical single-transit queue entry exists yet, so the qualifying branch has no real example, and it was only checked in Chromium at 390 px plus the Node builder tests.
