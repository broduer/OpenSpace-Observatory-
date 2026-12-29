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
  files. The single-transit and long-period search (§4d) reads all 799 cached sector
  light curves of the 163 flagged stars (12,332,546 cadences) and needs no network
  access.
* **Target pixel files:** the pixel-level check in §4c uses the public SPOC 2-minute
  target pixel files (TPFs) for the 6 planet candidates (28 sector files), cached
  under `data/cache/pixel/raw/` with their original SPOC names. A cached TPF is
  read directly and never re-downloaded; the results record `tpf_source` per
  sector and a top-level `cache` block.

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
   complete pre-extension records.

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
that dims once or twice in the archive. It reads every cached SPOC 2-minute sector of the
163 flagged stars (799 sectors, 12,332,546 cadences, Sectors 4–109) and does not assume a
period. `oso all` runs it after `oso report`; it needs no network access, writes
`results/longsearch.json` (copied to `web/public/data/longsearch.json`) and does not change
any periodic-search label. Without `--force` an existing file is reused when it satisfies
the request (a cached file with no validation is not reused when validation is requested);
`--limit N` restricts the run to the first N vetted stars for debugging and writes only
`results/longsearch.limitN.json` (canonical results and web copy stay untouched);
`--skip-validation` skips the injection test. The 193 survey stars that were not flagged
have no cached extra sectors and are not scanned by this stage.

**Detrending and scan.** Each sector is detrended with a long masked Savitzky–Golay
filter: 1.8-day window, order 2, 5 passes, masking residuals below −2σ and above +4σ, and
splitting the curve at gaps longer than 0.4 days. The residual is flux / trend − 1. A box
matched filter scans 8 durations from 0.96 to 12 hours (0.04–0.50 days); each box is
compared with sidebands from 0.75 to 2 durations on both sides, and its noise is the MAD
of the depth array over valid centres. A centre is a candidate peak when the matched-filter
SNR is ≥ 4.5, the peak is a local maximum (tested every second cadence) and a box of the
same duration has positive depth in the standard 0.75-day flattened residual `resid`. Peaks
are clustered per sector by non-maximum suppression; the top 6 per sector and the overall
top 15 are kept, with at most 15 fitted per star.

**Event fit and measurements.** Each peak is fitted in a window of ±max(1.5 × duration,
0.10 days) with a trapezoid (centre shift, depth, t14, flat fraction) plus a linear
baseline, using `scipy.optimize.least_squares` with a soft-L1 loss (at most 150 function
evaluations; t14 bounds 0.02–0.55 days). The local depth uses the fitted t14 with
in-transit ±0.45 t14 and out-of-transit wings from 0.65 to 2.0 t14, and requires at least
60% of the expected in-transit cadences, at least 10 cadences in each wing and a left/right
half-depth ratio ≥ 0.25. The same local measurement is made on the standard `resid` curve.
The single-event centroid compares the in-transit mean of `cent1`/`cent2` with the
out-of-transit local baseline; its significance combines both axes. Events enter the
reported list at local depth SNR ≥ 7 (649 events in this run).

**Classification (first match wins).** These classifications are separate from the 163
star labels:

1. `existing_signal` – the event time is within tolerance of primary or secondary phase of
   a stored ephemeris: the main signal, the refined extension ephemeris, every extension
   candidate and every BLS peak (candidate alternates have no independent t0 and are not
   separate ephemerides). Tolerance is
   max(1.2 × t14, 0.5 × max(ephemeris duration, t14) + 0.01, 0.06) days. 584 of the 649
   events match, on 125 stars.
2. `common_mode_suspect` – shallow events (depth < 2%) with SNR ≥ 5 on non-known stars form
   a coincidence pool; an event is flagged when at least 3 distinct stars in the same sector
   dim within ±0.5 days. 9 events are flagged.
3. `trend_suspect` – no positive dip of matching duration in the standard 0.75-day residual,
   or a residual that is too weak. For t14 > 0.27 days the residual needs SNR ≥ 2.0 and
   ratio ≥ 0.15; for shorter events it needs SNR ≥ 0.5. 20 events fail this test.
4. `blend_or_off_target` – single-event centroid significance > 4σ and offset > 0.02 pixel
   (≈ 0.4″). 0 events end in this class because existing-ephemeris matches take priority;
   15 events that match an existing ephemeris also carry a hard `centroid_off_target`
   flag and stay `existing_signal`. A significance > 4σ with a smaller offset is kept as a
   `centroid_high_sigma` warning.
5. `known_star_dip` – the star label is `known_object` (35 events).
6. `eclipsing_or_variable_dip` – the star label is `eclipsing_binary_candidate`, or the
   event is deep (≥ 2%), V-shaped with depth > 0.3% (ingress fraction > 0.38), asymmetric
   (half ratio < 0.5) or longer than 0.45 days (0 events).
7. `single_transit_candidate` – everything else (1 event). `planet_like` further requires
   depth ≤ 2%, half ratio ≥ 0.6, 0.03 ≤ t14 ≤ 0.42 days, ingress ≤ 0.38 (or depth ≤ 0.3%)
   and implied radius ≤ 2.5 R♃ if the dip is on the target.

**Result: OSO-050.** One event is a `single_transit_candidate`: OSO-050 (TIC 682491, star
label `inconsistent_signal`), Sector 5, BJD 1444.062, 6.94 hours, local depth
881 ± 37 ppm, SNR 23.6. The standard 0.75-day residual confirms it (462 ppm, ratio 0.52,
12.6σ), the half ratio is 0.75, the ingress fraction is 0.41 (warning `v_shaped_mild`), the
centroid offset is 0.0002 px (0.8σ), its window contains one other flagged star
(`n_coincident` = 2: itself plus OSO-008 at BJD 1443.81), below the common-mode threshold
of 3, and no existing ephemeris predicts it. With
R = 0.726 R☉ the implied radius is 0.21 R♃ (2.35 R⊕) if the dip is on the target. This is a
candidate, not a planet.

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
`eclipsing_or_variable_long_period` and `long_period_candidate`. In this run only seven stars
have two or more clean unmatched events. Two pairs pass the duration and depth cuts, and
both are refuted by covered epochs with no dip: OSO-091 (Δt = 23.03 d, P = 23.025 d,
duration ratio 1.13) predicts two covered epochs in Sectors 5 and 109 (local depths
−5960 ppm and −193 ppm), and OSO-136 (Δt = 35.55 d, P = 35.546 d) predicts one covered epoch
in Sector 109 (−848 ppm). **No long-period candidate is found.**

**Validation.** Box dips are injected at three positions (30%, 50% and 70% of the longest
segment) in 10 real cached sectors picked evenly through the sorted cache file list (median
noise near 1000 ppm, close to the archive median of 1059 ppm), then processed by the same
detrending, matched filter, residual veto and trapezoid refinement. Recovery
requires the matched-filter peak within 0.5 duration, the refined time within 0.5 duration,
a fitted duration within 0.5–1.8× the injected duration and local SNR ≥ 7; clean additionally
requires the residual veto and centroid test to pass. The 30 trials per duration and depth
give:

| Depth | 1.92 h | 4.08 h | 7.92 h | 12.0 h | All |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 300 ppm | 0/30 | 0/30 | 0/30 | 0/30 | 0/120 (0.0%) |
| 600 ppm | 3/30 | 4/30 | 3/30 | 1/30 | 11/120 (9.2%) |
| 1200 ppm | 10/30 | 11/30 | 10/30 | 8/30 | 39/120 (32.5%) |
| 2400 ppm | 20/30 | 15/30 | 13/30 | 8/30 | 56/120 (46.7%) |

The clean counts are 0, 11, 37 and 54 of 120. The sampled sectors have median noise near
1000 ppm per 2-minute cadence (archive median 1059 ppm), and 12-hour dips lose about a third
of their depth to the long filter; shorter-duration peaks at the edge of a 12-hour dip also
bias the fitted duration. Single-dip sensitivity is therefore low and complete only for deep
events. Individual transits of OSO-001 (724 ppm) are below the per-event threshold and remain
detected only by the stacked periodic pipeline. The validation block also records the
existing-ephemeris counts (584 of 649 events on 125 stars) and the systematics control counts
(9 common-mode, 20 trend-vetoed, 0 events ending as `blend_or_off_target`; 15 existing-signal
events also carry a hard centroid flag).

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
(`results/validation.json`):

* **Positive control:** five known TOIs are re-searched in a single sector and matched
  against the known period within 2%. Four of five are recovered. The miss (TOI 880.02,
  TIC 34077285, P = 2.574 d) has a stronger 6.39 d peak in the same sector, which
  dominates the periodogram; this is a known limitation of a single-sector blind search.
* **Injection–recovery:** trapezoidal transits are injected into real cleaned TESS light
  curves at 300, 600 and 1200 ppm. Recovery rates are 5/8, 8/8 and 8/8. Shallow planets
  near the noise floor are therefore missed, and completeness at 300 ppm is partial.
* **Single-dip injection–recovery (`oso longsearch`):** box dips at 300, 600, 1200 and
  2400 ppm and durations 1.92, 4.08, 7.92 and 12 hours are injected at three positions in
  each of 10 real cached sectors and recovered with the same single-event search. Rates
  across all durations are 0/120 (0.0%), 11/120 (9.2%), 39/120 (32.5%) and 56/120 (46.7%)
  (clean 0, 11, 37 and 54); details are in `results/longsearch.json` and §4d. Shallow single
  dips are largely missed.

## 7. Reproduce

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m oso prepare    # selection and catalogues (network)
.venv/bin/python -m oso survey     # BLS + Lomb-Scargle over the sample (network, resumable)
.venv/bin/python -m oso validate   # positive control + injection-recovery
.venv/bin/python -m oso vet        # full follow-up of flagged stars (network, resumable)
.venv/bin/python -m oso extend     # re-vet flagged stars on all other public TESS sectors
.venv/bin/python -m oso report     # results/ and web/public/data/
.venv/bin/python -m oso pixel      # TPF difference-image check for planet candidates (cached after first run)
.venv/bin/python -m oso longsearch # single-transit and long-period search over all cached sectors (no network)
cd web && npm install && npm run build && npm run start
```

The pipeline caches downloads, processed light curves, Gaia lookups, survey results,
vetting results and TESS target pixel files under `data/cache/`. Target pixel files
are kept in `data/cache/pixel/raw/<SPOC name>-s_tp.fits` (original SPOC names); a
second `oso pixel` run reads them with no network access, and the results log
`tpfs_from_cache`, `tpfs_downloaded` and `tpfs_cached_total` in the `cache` block.
Re-running `vet` without `--force` reuses successful cached targets; delete
`data/cache/vet/` to recompute everything. `oso pixel` writes `results/pixel_check.json`
and copies it to `web/public/data/`; without `--force` it merges new candidates into
an existing file, and `--id OSO-001` restricts the run to one candidate. `oso longsearch`
reads the cached sectors in `data/cache/proc/` (no network), writes
`results/longsearch.json` and copies it to `web/public/data/`; `--force` recomputes,
`--limit N` restricts the run to the first N vetted stars and writes only
`results/longsearch.limitN.json`; `--skip-validation` skips the single-dip injection test;
a cached file without validation is not reused when validation is requested. The full run
takes about 2.5 minutes on one CPU core
(≈ 92 s scan, a few seconds pairing, ≈ 45 s injection validation in this environment).

## 8. Known limitations

* Only 2-minute SPOC light curves were used: Sectors 108 and 109 for the full sample of
  356 stars, plus every other public SPOC 2-minute sector (1–107) for the 163 flagged
  stars. Full-frame image (QLP) light curves, 20-second/200-second cadences and Kepler/K2
  data were not used. The dedicated single-transit search (§4d) covers the same 799
  cached sectors of the 163 flagged stars (the 193 unflagged survey stars were not
  scanned), but its injection–recovery is low: 0.0% at 300 ppm, 9.2% at 600 ppm, 32.5%
  at 1200 ppm and 46.7% at 2400 ppm for single dips of 1.9–12 hours in real sectors whose
  median noise is about 1000 ppm per 2-minute cadence. Individual transits of OSO-001
  (724 ppm) are below its per-event threshold and are found only by the stacked periodic
  pipeline; shallow single transits are still missed. The long-period pairing found no
  candidate: only seven stars have two or more clean unmatched events, and the two pairs
  that pass the cuts are refuted by covered epochs with no dip. Eleven flagged stars have
  no public SPOC 2-minute data outside Sectors 108–109 and keep their 54-day result. (The separate 2025–2026
  confirmed-planet catalogue page lists confirmed planets with discovery year 2025 or
  2026 from the NASA Exoplanet Archive; it is not part of this survey.)
* TESS sectors are separated by gaps. A long-baseline check only covers predicted
  transits that fall inside observed sectors, and the refined period is searched only
  within ±1.5% in frequency of each 54-day candidate period, so an alias far from the
  54-day estimate would not be recovered.
* Several stars show rare deep eclipse-like dips at multiple epochs with no single
  period that fits all of them (e.g. TIC 78055898). These are reported as inconsistent
  signals, not as periodic eclipsing binaries; their true periods remain unresolved.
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
  2-minute TPFs for the planet candidates only: it fits the target PSF plus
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
  inconclusive.
* No candidate is a confirmed planet. Follow-up requires full pixel-level PRF/centroid
  analysis (the first-pass TPF screen here is not sufficient), spectroscopy and
  radial-velocity confirmation by professional astronomers.
