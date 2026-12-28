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
  files.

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

## 7. Reproduce

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m oso prepare    # selection and catalogues (network)
.venv/bin/python -m oso survey     # BLS + Lomb-Scargle over the sample (network, resumable)
.venv/bin/python -m oso validate   # positive control + injection-recovery
.venv/bin/python -m oso vet        # full follow-up of flagged stars (network, resumable)
.venv/bin/python -m oso extend     # re-vet flagged stars on all other public TESS sectors
.venv/bin/python -m oso report     # results/ and web/public/data/
cd web && npm install && npm run build && npm run start
```

The pipeline caches downloads, processed light curves, Gaia lookups, survey results
and vetting results under `data/cache/`. Re-running `vet` without `--force` reuses
successful cached targets; delete `data/cache/vet/` to recompute everything.

## 8. Known limitations

* Only 2-minute SPOC light curves were used: Sectors 108 and 109 for the full sample of
  356 stars, plus every other public SPOC 2-minute sector (1–107) for the 163 flagged
  stars. Full-frame image (QLP) light curves, 20-second/200-second cadences, Kepler/K2
  data and a dedicated single-transit search were not used; single dips appear only when
  the periodic search catches them. Eleven flagged stars have no public SPOC 2-minute
  data outside Sectors 108–109 and keep their 54-day result. (The separate 2025–2026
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
* No candidate is a confirmed planet. Follow-up requires pixel-level centroid/difference
  imaging, spectroscopy and radial-velocity confirmation by professional astronomers.
