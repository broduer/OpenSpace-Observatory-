# OpenSpace Observatory (OSO)

A public-data transit and variability search of **356 nearby FGK stars in TESS Sectors 108 and 109**, with the **163 flagged stars re-vetted on every other public 2-minute SPOC sector** (baselines up to ~8 years), a **dedicated single-transit and long-period search over all 799 cached sectors**, and a **global period-alias and harmonic search that resolves the 29 inconsistent signals** (12 as coherent stellar variability, 0 as a consistent period, 17 unresolved), **follow-up dossiers for all 6 planet candidates** (next observable transits, observatory visibility, radial-velocity and imaging work), built with a reproducible Python pipeline, a Next.js dashboard, and a separate catalogue of confirmed planets discovered in 2025–2026.

> **No planet here is a confirmed discovery.** Signals that survive the automatic checks are called *planet candidates*, *eclipsing-binary candidates*, *variable candidates* or *blend candidates*. "New" means a signal was not found in the catalogues checked on the snapshot date (2026-12-27). Every candidate needs independent follow-up by professional astronomers.

## Results at a glance

Snapshot: 2026-12-27/28 · TESS Sectors 108 + 109 for the full sample, plus all other public SPOC 2-minute sectors for flagged stars · baselines up to 8.0 years · SPOC 2-minute PDCSAP light curves.

| Stage | Count |
| --- | ---: |
| Stars observed in both Sectors 108 and 109 | 5,578 |
| After Tmag 7–11.5 and known TOI/planet-host cuts | 1,515 |
| FGK dwarfs kept after FITS-header cuts (Teff 4300–6800 K, log g ≥ 3.9, R 0.4–1.8 R☉) — the full sample | **356** |
| Light curves analysed in the initial search (2 sectors each) | 712 |
| Stars with a BLS peak ≥ 7.0 SNR / strong Lomb–Scargle variability | 154 / 114 |
| Unique stars flagged and fully vetted (including 9 variability-only) | **163** |
| Extra public SPOC light curves found and analysed for the flagged stars | **473** (for 152 of 163 stars; 11 have none) |
| Total light curves in the survey and extension | **1,185** (17 sectors: 4–8, 31–34, 61, 87–88, 98, 106–109) |
| Flagged stars re-vetted on the extended baseline | **145** (11 no extra sectors, 7 variability-only with no transit candidate) |
| Extended-baseline reach | median **7.9 yr**, max **8.0 yr** (2,934 d); 129 stars span more than a year |
| Candidate periods refined and checked | **924** (3-pass local BLS; 110 periods shifted by more than 0.1%) |
| Flagged stars that gained transit epochs | **125** (+6,070 covered transits; 7 other stars have 63 fewer at their corrected period; net +6,007) |
| Labels changed after the extended-baseline re-check | **33** (confidence changed for more stars, including 4 old strong binaries with no extra sectors that are now capped at low) |
| Planet candidates | **6** (1 strong, 5 low) |
| Eclipsing-binary candidates | **25** (2 strong, 7 moderate, 16 low) |
| Variable-star candidates | **5** |
| Blend candidates | **2** |
| Inconsistent signals | **29** |
| Known objects (already in a catalogue) | **85** |
| Weak signals (SNR < 7.5, or a single transit with no hard flag) | **11** |
| Single-transit search over all 799 cached sectors | 12.3 million cadences; **649** events at SNR ≥ 7, **584** predicted by existing ephemerides, **1** unmatched single-transit candidate (OSO-050) |
| Long-period pairing of clean unmatched events (P ≥ 20 d) | **0** new long-period candidates |
| Global period-alias and harmonic search (29 inconsistent signals) | 147 sectors, 2,256,953 cadences, **3,458** alias/harmonic periods: **12** resolved as coherent variability, **0** as a consistent period, **17** unresolved |
| Follow-up dossiers (6 planet candidates, 365-day window from 2026-12-30 00:00 UTC) | 9 observatory sites; **1,227** predicted transits, **617** observable (target altitude ≥ 30°, Sun altitude ≤ −12° at mid-transit); all 6 candidates have observable transits; 3 high RUWE, 4 with a Gaia neighbour inside the pixel |
| Multi-year validation (4 quiet stars, 4 sectors each, 5.8–8.0 yr; 256 injections) | Planets **43/48** labelled planet candidate (detected 46/48); binary false positives **101/144** labelled eclipsing binary, **118/144** not labelled planet; blend false positives **30/64** labelled blend, **32/64** not labelled planet (light-curve centroid channel only) |

### Planet candidates

| OSO ID | TIC | Confidence | Period | Depth | BLS SNR | Transits (sectors) | Warnings |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| OSO-001 | 121589312 | **strong** | 17.093 d | 724 ppm | 10.6 | 3 (3) | Gaia RUWE 3.30 |
| OSO-002 | 33552799 | low | 0.74610 d | 452 ppm | 21.2 | 116 (4) | Out-of-transit modulation (57% of depth, 9.6σ); VSX neighbour; RUWE 1.74 |
| OSO-003 | 24399433 | low | 0.541758 d | 210 ppm | 20.2 | 301 (7) | Out-of-transit modulation (41% of depth, 5.1σ); duration 3.3× circular expectation |
| OSO-004 | 441507299 | low | 37.615 d | 307 ppm | 11.2 | 2 (4) | Only two transits; centroid warning (11 millipixel offset); RUWE 8.40 |
| OSO-005 | 441128616 | low | 17.054 d | 405 ppm | 10.6 | 2 (4) | Only two transits; centroid warning |
| OSO-006 | 24623618 | low | 35.557 d | 534 ppm | 10.2 | 5 (6) | VSX variable nearby; centroid warning |

**OSO-001 · TIC 121589312** is the only strong planet candidate. The 54-day survey had flagged it as an inconsistent signal at half the true period (9.009 d) because alternate epochs missed. One extra sector (Sector 5, 2018) combined with Sectors 108–109 (2026) selects 17.093 d, refined from a 54-day follow-up peak at 17.122 d. Three transits across 8 years agree in depth (724 ± 73 ppm, reduced χ² 2.9), the trapezoid fit is flat-bottomed (ingress fraction 0.11), the duration is 0.85× the circular-orbit expectation for a 3.5 R⊕ radius if on the target, the photocenter significance is 3.7σ with a 1.2 millipixel offset, and no secondary or odd/even flag fired. "Strong" means only that it passed every automatic test; radial-velocity and pixel-level follow-up are still needed.

**OSO-002 · TIC 33552799** and **OSO-003 · TIC 24399433** repeat across many sectors and 300+ transits but show a folded light curve that varies smoothly outside transit (ellipsoidal/phase-curve or stellar variability) and a wide transit box; both are kept as low-confidence planet candidates with `phase_curve_modulation` warnings (they were an eclipsing-binary candidate and a low-confidence planet candidate in the 54-day run, respectively). **OSO-004**, **OSO-005** and **OSO-006** have only two to five transits each; OSO-006 prefers twice the 54-day period (35.557 d, 5 consistent transits instead of 2–3 inconsistent ones at 18.44 d).

#### Pixel-level check (TESS target pixel files)

A first-pass difference-image screen of all six planet candidates uses the SPOC 2-minute target pixel files (TPFs) for every sector in each candidate's `sectors_used` (28 sector TPFs; one TESS pixel is about 21″, 19.4–21.1″ across these files, and angular offsets use each TPF's WCS scale). For each transit it builds a local per-pixel difference image, fits the target PSF plus two gradients and a constant, and combines the amplitude and centroid offset across sectors. The results are on the dashboard (`/#pixel` and each candidate page) and in `results/pixel_check.json`. Full details are in [docs/METHODS.md](docs/METHODS.md#4c-pixel-level-difference-image-check-planet-candidates).

The check is repeatable: downloaded TPFs are cached under `data/cache/pixel/raw/` with their original SPOC names, so a second `python -m oso pixel` run needs no network. The results record `tpf_source` (`cache` or `download`) for each sector and a top-level `cache` block (this run: 28 target pixel files read from cache, 0 downloaded). Only `QUALITY = 0` cadences with finite pixel flux and pointing enter the fit; manual-exclude cadences (quality bit 8, no pointing solution) are counted separately and not fitted.

| OSO ID | Verdict | Pixel amplitude | Offset from target | Sectors used | Warnings |
| --- | --- | ---: | ---: | ---: | --- |
| OSO-001 | inconclusive | 658 ± 404 ppm (1.6σ) | 0.70 ± 0.44 px (14.5″ ± 9.1″) | 3/3 | S108/S109 cadence coverage 51.5%/55.3%; sector shifts disagree |
| OSO-002 | on_target | 393 ± 35 ppm (11.3σ) | 0.15 ± 0.31 px (3.2″ ± 6.3″) | 4/4 | 8/31 transits partial in S107; sector shifts disagree |
| OSO-003 | on_target | 229 ± 41 ppm (5.6σ) | 0.35 ± 0.17 px (7.0″ ± 3.5″) | 7/7 | 11/39 transits partial in S108 |
| OSO-004 | inconclusive | 355 ± 168 ppm (2.1σ) | 0.23 ± 0.33 px (4.6″ ± 6.6″) | 1/4 | S4 excluded (baseline outlier); S31/S109 not covered |
| OSO-005 | inconclusive | −141 ± 156 ppm (−0.9σ) | 1.29 ± 0.89 px (25.7″ ± 17.8″) | 2/4 | S4/S31 transits in gaps; S109 30% covered |
| OSO-006 | inconclusive | 376 ± 318 ppm (1.2σ) | 0.22 ± 0.19 px (4.4″ ± 3.8″) | 4/6 | S5/S109 not covered |

*Sectors used = sectors with a usable measurement in the combined fit / sectors checked (an outlier-excluded sector counts as not used).*

**OSO-001 pixel check:** the three transits give per-sector amplitudes of 1756 ± 476 ppm (Sector 5), 181 ± 270 ppm (Sector 108) and 854 ± 340 ppm (Sector 109), and a combined 658 ± 404 ppm (SNR 1.6) with a centroid offset of 0.70 ± 0.44 px = 14.5″ ± 9.1″ from the target (1.6σ). The pixel amplitude agrees with the light-curve depth (724 ± 73 ppm) and the offset is consistent with the target: there is no evidence for an off-target blend. The standalone pixel-level detection is below 3σ, so the verdict is **inconclusive**, and the per-sector centroid shifts disagree (reduced χ² 9.5 in y). Gaia DR3 lists no neighbour within 40″. This screen does not confirm the transit; full PRF/centroid analysis is still needed. "On target" for OSO-002 and OSO-003 means only that the dimming centroid agrees with the target within this test's precision; no candidate is a confirmed planet.

**OSO-001 data gaps (Sectors 108 and 109):** each transit window holds 132 in-transit cadences (396 across the three transits). Sector 5 uses all 132. Sector 108 uses 68, loses 55 to data gaps (41.7%) and has 9 manual-exclude cadences; Sector 109 uses 73, loses 21 to gaps (15.9%) and has 38 manual-exclude cadences. In total 273 of 396 in-transit cadences are used (68.9%), 76 are lost to data gaps and 47 are flagged manual exclude (quality bit 8, no pointing solution). The gaps are real, not a pixel-check filter: the light curves and the TPF files both hold placeholder rows with no time or flux (quality bit 4, Earth point), and the nearest finite row is 0.211 d away. **No cadences were recovered (0 of 76 gap rows, 0 of 47 manual-exclude rows):** the gap rows hold no data in these files, and an exploratory attempt to add the manual-exclude rows with interpolated pointing (not kept in the repository) failed validation: the Sector 109 amplitude became 8161 ± 2895 ppm (the formal error grew from 287 to 2875 ppm), Sector 108 gave an unconstrained centroid, and the combined amplitude was 806 ± 822 ppm (SNR 1.0). The check therefore keeps the strict `QUALITY == 0` filter and reports the lost cadences instead of using them.

**Former top candidate downgraded:** TIC 682491 (54-day OSO-001, P = 17.07 d, two transits) is now **OSO-050, inconsistent_signal**, after Sectors 5, 32, 106 and 107 added transits whose depths do not agree across epochs or sectors. In total 33 stars with extra sectors changed label: 18 eclipsing-binary candidates and 3 weak signals became inconsistent signals, 3 inconsistent signals became weak signals, 2 inconsistent signals became planet candidates (TIC 121589312, TIC 441507299) and 2 planet candidates became inconsistent signals (TIC 682491, TIC 229080275); single targets moved eclipsing binary → planet (TIC 33552799), weak → eclipsing binary (TIC 206712210), planet → variable (TIC 51926419), eclipsing binary → weak (TIC 30927998) and planet → weak (TIC 49614495). The current coherence rules were also applied to the 11 stars with no extra sectors, which changed no labels but capped four old strong binaries (OSO-018 to OSO-020 and OSO-027) at low confidence.

#### Follow-up dossiers (planet candidates)

Each of the 6 planet candidates has a follow-up dossier that states when its transits can be observed from the ground, which observatories can see them, and what radial-velocity and imaging work is still needed. `python -m oso dossier` predicts transits over a 365-day window from the stored ephemeris (t₀ in BTJD corrected from TDB to UTC) and screens nine approximate sites: a transit counts as observable when the target is at altitude ≥ 30° and the Sun is at altitude ≤ −12° at predicted mid-transit. Weather, moonlight, telescope pointing limits and instrument availability are ignored. The stellar mass is estimated from TIC log g and radius, then the radial-velocity semi-amplitude K = 28.4329 M★^(−2/3) (P/365.25)^(−1/3) m/s for 1 M♃ (circular, edge-on), scaled to 1 and 10 M⊕; the 5σ epoch count assumes 1.5 m/s per-epoch precision, with at least 12 spectra recommended. Imaging needs combine Gaia RUWE, neighbours inside 21″, VSX/ASAS-SN variables, the centroid test and the pixel-level verdict, with a benchmark of Δmag ≥ 5 at 0.1–1.5″ plus wide-field imaging to 21″. **These are planning aids: no observations are scheduled or taken, and no candidate is a confirmed planet.** Full texts, site-by-site counts and all limits are on `/followup` and in [docs/METHODS.md](docs/METHODS.md#4f-follow-up-dossiers-planet-candidates).

| OSO ID | Next observable transit (UTC) | Site (altitude, sites passing) | Observable / predicted transits | Best site (count) | RV K(10 M⊕) | 5σ epochs (plan) | Main imaging need |
| --- | --- | --- | ---: | --- | ---: | ---: | --- |
| OSO-001 | 2027-01-01 13:16 | Siding Spring (71°, 1) | 10 / 22 | Siding Spring (4) | 2.26 m/s | 23 (46) | High RUWE 3.30; pixel check inconclusive; no Gaia neighbour within 21″ |
| OSO-002 | 2026-12-30 16:19 | Siding Spring (49°, 1) | 254 / 489 | Paranal (72) | 6.90 m/s | 3 (12) | 4 Gaia neighbours inside the pixel (brightest ΔG 3.46 at 10.8″); VSX ROT neighbour at 11.5″ (P = 0.787 d); RUWE 1.74; pixel check on target |
| OSO-003 | 2026-12-30 06:11 | Cerro Tololo (57°, 3) | 336 / 674 | Cerro Tololo (105) | 7.69 m/s | 2 (12) | 1 Gaia neighbour inside the pixel at 12.1″ (ΔG 5.12); pixel check on target |
| OSO-004 | 2027-01-25 02:46 | Paranal (44°, 5) | 3 / 10 | Paranal (2) | 1.52 m/s | 49 (98) | High RUWE 8.40; pixel check inconclusive; centroid warning; no Gaia neighbour within 21″ |
| OSO-005 | 2027-02-21 19:13 | Sutherland (32°, 1) | 9 / 22 | Siding Spring (4) | 2.19 m/s | 24 (48) | 2 Gaia neighbours inside the pixel (9.2″ and 13.3″); pixel check inconclusive; centroid warning |
| OSO-006 | 2027-01-17 02:56 | Cerro Tololo (85°, 3) | 5 / 10 | Cerro Tololo (2) | 1.78 m/s | 36 (72) | VSX ROT neighbour at 15.1″ and a bright Gaia neighbour at 14.9″ (ΔG 2.64, crowding 8.8%); pixel check inconclusive; centroid warning |

*Committed snapshot: planning window 2026-12-30 00:00 UTC → 2027-12-30 00:00 UTC; 1,227 predicted transits, 617 observable. OSO-005's next predicted transit (2027-01-01 15:21 UTC) has no site meeting the cuts, so its first observable transit is 2027-02-21 19:13 UTC. Best site is ranked by observable-transit count. `oso dossier` always recomputes (dates move with the start time), writes `results/dossiers.json` and `web/public/data/dossiers.json` in about 4 s with no network access, and accepts `--start <ISO UTC>` for a reproducible window and `--limit N` to write a debug copy `results/dossiers.limitN.json` only.*

### Single-transit and long-period search

A periodic search misses a star that dims only once or twice in the archive. `python -m oso longsearch` scans every cached SPOC 2-minute sector of the 163 flagged stars (799 sectors, 12.3 million cadences, Sectors 4–109) without assuming a period. Each sector gets a long 1.8-day masked Savitzky–Golay detrending, then a box matched filter over 0.96–12 hour durations. The strongest peaks are fitted with a trapezoid plus a linear baseline; an event needs at least 60% in-transit coverage and local depth SNR ≥ 7 to be reported. This stage covers the 163 flagged stars; the other 193 survey stars that were not flagged have no cached extra sectors and were not scanned.

| Single-transit classification (SNR ≥ 7) | Events |
| --- | ---: |
| Predicted by an existing ephemeris (primary or secondary phase of the main signal, refined extension ephemeris, extension candidates or BLS peaks) | 584 |
| Common-mode suspect (≥ 3 distinct non-known stars dimming within ±0.5 d in the same sector) | 9 |
| Trend suspect (no positive, matching dip in the standard 0.75-day flattened residual) | 20 |
| Dip on a known object | 35 |
| Off-target blend (centroid shift > 4σ and > 0.02 px) | 0 (15 existing-signal events also carry a hard centroid flag) |
| Eclipsing-binary-like dip | 0 |
| **Single-transit candidate** | **1** |

**OSO-050 · TIC 682491** (star label `inconsistent_signal`), Sector 5, BJD 1444.062, is the only unmatched single-transit candidate. It lasts 6.94 hours with a local depth of 881 ± 37 ppm (SNR 23.6) and is confirmed in the standard 0.75-day residual (462 ppm, 0.52×, 12.6σ). The half ratio is 0.75, the ingress fraction is 0.41 (mild V-shape warning), the single-event centroid shift is 0.0002 px (0.8σ), its window contains one other flagged star (`n_coincident` = 2, itself plus OSO-008 at BJD 1443.81), below the common-mode threshold of 3, and no existing ephemeris predicts it. If the dip is on the target, the implied radius is 0.21 R♃ (2.35 R⊕). It is a candidate, not a planet: radial-velocity and pixel-level follow-up are needed to rule out a blend or a stellar event.

**Long-period pairing finds no new candidate.** Clean events not predicted by an existing ephemeris are paired across sectors when their durations agree within a factor 1.8 and their depths within max(3σ, 35%); every alias P = Δt/n ≥ 20 days is checked against every predicted epoch inside observed data. One missing covered epoch refutes an alias, and at least one extra consistent epoch makes it "supported". Only seven stars have two or more clean unmatched events. Two pairs pass the duration and depth cuts, and both are refuted by covered epochs with no dip: OSO-091 (Δt = 23.03 d, P = 23.025 d) predicts two covered epochs in Sectors 5 and 109, and OSO-136 (Δt = 35.55 d, P = 35.546 d) predicts one covered epoch in Sector 109. No period survives. Events already matched to an existing ephemeris are not paired, because any long period built from them would be an alias of the known signal.

**Validation of the single-event search.** Box dips were injected at three positions in 10 real cached sectors (30 trials per depth and duration) and run through the same search:

| Injected depth | Recovered (SNR ≥ 7, right time, duration within 0.5–1.8×) | Clean |
| ---: | ---: | ---: |
| 300 ppm | 0 / 120 (0.0%) | 0 / 120 (0.0%) |
| 600 ppm | 11 / 120 (9.2%) | 11 / 120 (9.2%) |
| 1200 ppm | 39 / 120 (32.5%) | 37 / 120 (30.8%) |
| 2400 ppm | 56 / 120 (46.7%) | 54 / 120 (45.0%) |

Single-dip sensitivity is low: the sampled sectors have median noise near 1000 ppm per 2-minute cadence, and 12-hour dips lose about a third of their depth to detrending. The single-transit search is complete only for deep dips; individual transits of OSO-001 (724 ppm) are below its per-event threshold and are still found only by the stacked periodic pipeline. Full method and thresholds: [docs/METHODS.md](docs/METHODS.md#4d-single-transit-and-long-period-search).

### Notable eclipsing-binary candidates (not planets)

* **OSO-007 · TIC 178352046** — P = 5.7799 d, 3.7% deep primary, BLS SNR 702, 27 transits across 7 sectors spanning 8 years; deep transit plus an off-phase secondary dip. The 54-day period (5.78004 d) was slightly off and made Sector 5 look inconsistent; the refined period restores coherent depths across all sectors (only a mild depth-scatter warning remains).
* **OSO-008 · TIC 279537689** — P = 23.236 d, 6.4% deep, SNR 558, two transits: V-shaped, large implied radius and a phase-0.5 secondary eclipse.
* **OSO-009 to OSO-015** — seven moderate-confidence binaries (P = 0.60–15.5 d, depths 0.04–3.65%, 2–131 transits), kept moderate only when depths are consistent across epochs and sectors; repeated secondary eclipses, deep primaries or V-shapes rule them out as planets.
* **OSO-017 · TIC 672624**, **OSO-021 · TIC 32498273** (both strong in the 54-day run) and **OSO-022 · TIC 100656225** keep their binary indicators but drop to **low** confidence because depths or shapes change between epochs or sectors. **OSO-018 to OSO-020** and **OSO-027** have no extra sectors and are also capped at low under the consistency rule.
* **OSO-045 · TIC 78055898** (formerly a single-transit EB candidate) is reported as an inconsistent signal, not an eclipsing binary. Its stored 12.9936-day BLS signal fails epoch and sector consistency, and the global period-alias and harmonic search finds no consistent alias or harmonic dip period (0 of 126 candidates pass). The star is instead resolved as coherent periodic stellar variability at **4.0194 d** (Lomb–Scargle power 0.644, amplitude 34,021 ppm, 94.3% of the raw scatter explained, phase scatter 13.2°, amplitude in 5 of 6 sectors). The 12.99-day dips are not supported; it is not a planet and the label stays `inconsistent_signal`.

The full vetted table, with every flag and catalogue check, is in `results/candidates.csv` / `results/candidates.json` and on 163 static pages of the dashboard (`/candidates/OSO-001` … `/candidates/OSO-163`). The complete pre-extension 54-day records are kept in `results/vetted_54d.json`.

### Validation of the search code

From `results/validation.json`:

* **Positive control:** 4 of 5 known TOIs re-detected at the known period within 2% in a single sector (TOIs 495.01, 2768.01, 418.01, 423.01). The miss, TOI 880.02 (TIC 34077285, P = 2.574 d), has a stronger 6.39 d signal in the same data that wins the periodogram.
* **Injection–recovery** into real cleaned light curves: 300 ppm → 5/8 recovered, 600 ppm → 8/8, 1200 ppm → 8/8. Shallow planets near the noise floor can be missed.
* **Multi-year planets:** 256 signals were injected into the real four-sector light curves of the quietest weak-signal stars (OSO-157 and OSO-159, sectors 6/33/108/109, 7.88 yr; OSO-160, sectors 34/61/108/109, 5.79 yr; OSO-153, sectors 4/31/108/109, 8.03 yr), re-flattened per sector and vetted and classified with the extended-baseline code at the known injected ephemeris. Planet depths 300/600/1200 ppm at periods 3.7–29.7 d: **43/48 (89.6%) labelled planet candidate**, **46/48 (95.8%) detected**. By depth: 300 ppm 13/16, 600 ppm 15/16, 1200 ppm 15/16. By period bin: 3–5 d 12/12, 5–10 d 9/12, 10–20 d 12/12, 20–40 d 10/12. By covered-transit count: 1–4 10/12, 5–9 12/12, 10–19 9/12, 20+ 12/12. The two misses beyond detection are weak signals at 300 ppm with 4 transits (SNR ≈ 6.3); the three inconsistent signals are all in the 5–10 d bin on OSO-153 (hard `sector_inconsistent`).
* **Binary false positives:** secondary-eclipse, odd/even (100%/55%) and V-shaped binaries at 3000/6000/12000 ppm: **101/144 (70.1%) labelled eclipsing binary**, **118/144 (81.9%) not labelled planet**; all 144 were detected. Secondary eclipses 48/48; odd/even 31/48 (17 `inconsistent_signal`); V-shape 22/48 (by depth: 0/16 labelled eclipsing binary at 3000 ppm, 6/16 at 6000 ppm and 16/16 at 12000 ppm; shallow V-shapes stay planet candidates because the hard V-shape rule needs fitted depth > 0.3%). By depth: 3000 ppm 26/48, 6000 ppm 32/48, 12000 ppm 43/48. By period: 32/36, 28/36, 25/36, 16/36. By transit count: 16/36, 25/36, 28/36, 32/36.
* **Blend false positives:** diluted dips with an in-transit centroid shift of depth × 3.0 px at 3000/6000/12000/24000 ppm: **30/64 (46.9%) labelled blend**, **32/64 (50.0%) not labelled planet**; all 64 detected. At 3000 and 6000 ppm the fitted shift is 0.009–0.018 px, below the 0.02 px hard threshold, so all 32 are labelled planet candidates (0/16 and 0/16 recovered). At 12000 ppm 16/16 and at 24000 ppm 14/16 are labelled blend (2 deep cases are labelled eclipsing binary first). This tests the light-curve centroid channel only; Gaia-neighbour and pixel-level checks are separate. All cases are vetted at the known injected ephemeris: blind period discovery is covered by the single-sector test, and extended-baseline period refinement is not tested here. The Methods page tables show per-slice recovered, not-labelled-planet and detected rates plus final label counts. The 256-case multi-year stage took 139 s in this run.

### Confirmed planets discovered by others in 2025–2026

The `/worlds` page lists **645 confirmed planets** with discovery year 2025 or 2026 in the NASA Exoplanet Archive (archive `disc_year`: 246 in 2025, 399 in 2026), out of 6,488 confirmed planets in the archive snapshot. **None was discovered by this project.** They are included as context and are credited to the teams and facilities that found them (TESS, Gaia, JWST, ground-based surveys and others).

## The dashboard

A Next.js 16 app in `web/` shows the results honestly and interactively:

* **`/`** — survey overview: headline counts, highlighted planet candidate with a phase-folded transit chart, an interactive sky map of all 356 stars, a filterable/searchable candidate table (20 rows at a time) with sectors and baseline shown for each target, a **Pixel-level check** section with a card per planet candidate (verdict, amplitude with error, SNR, centroid offset, cadence accounting), a **Follow-up dossiers** section (next observable transit per planet candidate with site, RV benchmark and imaging focus), a **Single-transit and long-period search** section with the unmatched candidate and single-dip injection–recovery results, a **Global period-alias and harmonic search** section with the OSO-045 variability solution and all 29 inconsistent-signal outcomes, an **Extended baseline** section (extra light curves, baseline reach, label changes), **validation results** (positive control, single-sector injection–recovery and multi-year planet/binary/blend recovery rates by depth, period and transit count), and a preview of the 2025–2026 confirmed-planet catalogue.
* **`/followup`** — follow-up dossiers for the 6 planet candidates: summary table, then per-candidate cards with the next 8 observable transits (UTC mid-transit, window, sites and altitude), all 9 sites ranked by observable count with next date and maximum altitude, radial-velocity work (K for 1, 10 M⊕ and 1 M♃, epoch estimate, instrument examples and caveats) and imaging work (benchmarks, findings, Gaia neighbours, VSX/ASAS-SN and centroid/pixel clues), plus the honest limits. Nothing on the page is a scheduled observation or a confirmed planet.
* **`/worlds`** — searchable, sortable catalogue of the 645 confirmed planets, with method and facility filters.
* **`/methods`** — pipeline stages (including the extended-baseline re-check, the pixel-level check, the single-transit/long-period search, the global period-alias and harmonic search and the follow-up dossiers), pixel-check verdict definitions, data-gap and cache notes, validation (positive control, single-sector injection–recovery, multi-year planet/binary/blend injections with full depth, period, transit-count and binary-channel tables including not-labelled-planet and detected rates and label counts, and single-dip injection–recovery), exact classification thresholds, follow-up dossier formulas, observatory-site table and limits, data sources and caveats.
* **`/candidates/[id]`** — one report per vetted target: **Extended baseline check** panel (54-day vs extended period, transits before/after, candidate periods evaluated), light-curve tabs (transit zoom, full orbit, time series), vetting tests, flags, a **Global period-alias and harmonic search** panel for the 29 inconsistent signals (outcome, variability solution, candidate counts), a **Follow-up dossier** panel for planet candidates (next observable transit with site and altitude, observable/predicted counts, RV K(10 M⊕) and epoch estimate, imaging clues, link to `/followup#oso-…`), a **Pixel-level check** panel for planet candidates (verdict, amplitude, SNR, centroid offset, cadence accounting, per-sector measurements), other periods evaluated, catalogue checks, Gaia neighbours, data links and previous/next navigation.

## Repository layout

```
oso/                    Python package (pipeline)
  catalog.py            catalogue downloads and TIC/position matching
  tess.py               light-curve download, cleaning, detrending, stitching, cache
  transit.py            BLS search, per-transit vetting, trapezoid fit, centroid, duration, modulation
  variability.py        Lomb-Scargle variability search
  followup.py           VSX/ASAS-SN/Gaia (VizieR)/ExoFOP cross-checks
  extension.py          other-sector discovery, stitching, 3-pass ephemeris refinement and re-vetting
  pixel.py              first-pass TPF difference-image localisation check for planet candidates
  longsearch.py         single-transit and long-period search over every cached 2-minute sector
  aliassearch.py        global period-alias and harmonic search over all sectors for inconsistent signals
  dossiers.py           follow-up dossiers for planet candidates: transit visibility, RV and imaging work
  classify.py           explicit rule-based labels, flags and implied radii
  pipeline.py           prepare → survey → vet → report orchestration
  validate.py           positive control, single-sector injection-recovery and multi-year planet/binary/blend injection validation
  report.py             results/ and web/public/data/ exports
  cli.py                `python -m oso {prepare,survey,vet,extend,validate,pixel,longsearch,aliassearch,dossier,report,all}`
docs/METHODS.md         full methodology, thresholds, validation and limitations
results/                generated results (JSON/CSV): summary, candidates, recent planets,
                        validation, pixel_check.json, longsearch.json, aliassearch.json, dossiers.json,
                        survey raw records, vetted raw records (extended), 54-day backup (vetted_54d.json), target tables
web/                    Next.js dashboard (static export of all pages at build time)
web/public/data/        JSON/CSV payloads copied by `oso report`, `oso pixel`, `oso longsearch`, `oso aliassearch` and `oso dossier`
tests/test_oso.py       112 unit tests (unittest)
data/cache/             downloads and caches (git-ignored, rebuilt by the pipeline):
                        proc/tic_{tic}_s{sector}.npz, ext/sectors/tic_{tic}.json by MAST
                        discovery, ext/tic_{tic}.json extension records, ext_sectors_probe.json,
                        pixel/raw/ target pixel files
```

## Run it

Python 3.12 was used (requirements pin astropy 8.0.3, numpy 2.5.5, scipy 1.18.1, pandas 2.3.3).

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt

.venv/bin/python -m oso prepare    # catalogues + sample selection (network)
.venv/bin/python -m oso survey     # BLS + variability search, 356 stars (network, resumable)
.venv/bin/python -m oso validate   # positive control + single-sector and multi-year injection-recovery (~4 min)
.venv/bin/python -m oso vet        # full follow-up of 163 flagged stars (network, resumable)
.venv/bin/python -m oso extend     # re-vet flagged stars on all other public TESS sectors
.venv/bin/python -m oso report     # write results/ and web/public/data/
.venv/bin/python -m oso pixel      # TPF difference-image check for the planet candidates (cached after first run)
.venv/bin/python -m oso longsearch # single-transit and long-period search over all cached 2-minute sectors
.venv/bin/python -m oso aliassearch # global period-alias and harmonic search for the 29 inconsistent signals
.venv/bin/python -m oso dossier --start 2026-12-30T00:00:00Z # follow-up dossiers for the 6 planet candidates (no network)

.venv/bin/python -m unittest tests.test_oso     # 112 tests
```

Every full `oso vet` run writes the 54-day results to both `results/vetted_raw.json` and the backup `results/vetted_54d.json`; `oso extend` always reads that backup (and refuses to start if it is missing while `vetted_raw.json` already holds extended records), discovers and downloads all extra public SPOC 2-minute sectors for the flagged stars (network, resumable), refines and re-vets each target, and rewrites `results/vetted_raw.json`. `oso validate` writes `results/validation.json` with the positive control, the single-sector injection–recovery cells and the multi-year planet/binary/blend injection blocks; without `--force` it reuses a cached file only when all three stages have cases, and `--force` recomputes (about 4 minutes here, including 139 s for the 256-case multi-year stage). `oso all` runs prepare, survey, vet, extend, validate, report, longsearch, aliassearch and dossier. `oso longsearch` reads the cached sectors under `data/cache/proc/` (no network), writes `results/longsearch.json` and copies it to `web/public/data/`; without `--force` it reuses an existing file when it satisfies the request (a cached file with no validation is not reused when validation is requested), and `--skip-validation` skips the single-dip injection test. `--limit N` is a debug option: it writes `results/longsearch.limitN.json` and leaves the canonical results and web copy untouched. `oso aliassearch` reads the same cached sectors (no network), analyses only the 29 stars labelled `inconsistent_signal`, writes `results/aliassearch.json` and copies it to `web/public/data/`; without `--force` it reuses a cached file only when the method string, settings and ordered star IDs still match (and restores the web copy if missing or stale), `--limit N` writes `results/aliassearch.limitN.json` only, and `--force` recomputes (183 s with 4 workers in this run). `oso pixel` fetches the SPOC 2-minute target pixel files for every sector of each planet candidate and caches them under `data/cache/pixel/raw/` (so later runs need no download), writes `results/pixel_check.json` and copies it to `web/public/data/`; `--id OSO-001` checks one candidate, and `--force` replaces the file instead of merging. `oso dossier` reads only local results (`results/vetted_raw.json`, `results/pixel_check.json`; no network), always recomputes, writes `results/dossiers.json` and copies it to `web/public/data/dossiers.json` (about 4 s for the 6 candidates); `--start 2026-12-30T00:00:00Z` sets the planning start in UTC (default: current time) for a reproducible window, and `--limit N` runs on the first N planet candidates and writes only `results/dossiers.limitN.json`. Dashboard:

```bash
cd web
npm install
npm run build
npm run start        # serves http://localhost:3000 (use `npm run dev` for development)
```

The pipeline caches catalogue files, processed light curves, Gaia lookups, survey results, vetting results, extension results and TESS target pixel files (`data/cache/pixel/raw/`) under `data/cache/`. Re-running `vet` or `extend` without `--force` reuses successful cached targets; pass `--force` to recompute. `oso pixel` reads a cached TPF whenever one exists and downloads only missing files.

## Method summary

1. **Sample:** MIT 2-minute target lists of Sectors 108 and 109 → stars in both → Tmag 7–11.5 and not known TOI/planet hosts → FITS headers read by HTTP Range request → FGK dwarfs (Teff 4300–6800 K, log g ≥ 3.9, R 0.4–1.8 R☉). All 356 that pass are used.
2. **Light curves:** SPOC PDCSAP from the public MAST S3 bucket; QUALITY = 0; 6σ positive-outlier and catastrophic-dip clipping; robust Savitzky–Golay detrending (0.75 d window) with transit/flare masking; the two sectors are stitched into a 54-day curve.
3. **Search:** astropy BLS on the primary sector (0.5–13 d, 8 durations) plus a follow-up search on the stitched curve (0.5–20 d, 3 durations, 2P and P/2 harmonics, and the original survey peak); 20-minute-binned Lomb–Scargle from 0.05 d to half the baseline. A star is flagged at BLS SNR ≥ 7.0 or strong variability (FAP < 1e-6, power > 0.1, amplitude > 1200 ppm), giving 163 stars.
4. **Vetting:** per-transit depths, odd/even test, secondary-eclipse search at phase 0.5 and over up to 71 phases (0.15–0.85, kept at least 2.5 durations clear of the primary), out-of-transit folded-curve modulation, trapezoid shape fit, photocenter shift, Keplerian duration check and per-sector depth consistency.
5. **Extended baseline:** for every flagged star, all other public SPOC 2-minute sectors (1–107) are looked up on MAST, cleaned and flattened with the same code and stitched with Sectors 108 and 109 (473 extra light curves for 152 stars; 11 stars have none and keep their 54-day result; 7 stars with extra sectors had no transit-shaped candidate to refine and keep their variability or known-object classification). Every 54-day candidate period — primary, 2× primary, alternates and top follow-up BLS peaks — is refined with a three-pass local BLS (coarse 1/(5T), fine, then ultra-fine so phase holds to 5% of a duration across the full baseline, capped at 161 steps). The candidate with at least two individually detected epochs and the highest mean-depth significance wins; if none is detected, the refined old ephemeris is still tested when two or more predicted transits have data. The chosen ephemeris is re-vetted with every test in step 4 and re-classified. 924 candidate periods were evaluated across 145 stars and 33 labels changed.
6. **Catalogue checks:** NASA Exoplanet Archive TOI and confirmed-planet tables (TIC + 25″), AAVSO VSX (30″), ASAS-SN (45″), Gaia DR3 neighbours (40″, with crowding and RUWE), Gaia DR3 variability classes and eclipsing-binary membership via VizieR, and ExoFOP-TESS TOI/CTOI/planet counts.
7. **Labels:** fixed rules in priority order — known object → already reported candidate → eclipsing binary candidate (strong / moderate / low) → blend candidate → inconsistent signal → planet candidate (strong / moderate / low) → variable candidate → weak signal. Eclipsing-binary candidates need at least two transits and consistent depths/shapes for "moderate" or "strong"; signals whose depth or shape is inconsistent across epochs or sectors are capped at low (binary) or become inconsistent signals. A star needs at least two sectors for a strong planet candidate, and signals that change depth by more than 25% RMS (reduced χ² > 5) or show out-of-transit folded modulation fail the strong/moderate planet tests. Every firing test adds a flag with its measured value.
8. **Pixel-level check (planet candidates only, after labelling):** for each of the 6 planet candidates, the SPOC 2-minute TPF of every sector with a transit is fetched (cached under `data/cache/pixel/raw/`); for each transit a local per-pixel difference image is built with linear time + pointing (`POS_CORR1/2`) detrending and fitted with the target PSF plus two gradients and a constant. The dimming amplitude, centroid offset and a verdict (`on_target`, `off_target` or `inconclusive`) are combined over sectors, with errors from random control epochs or transit-to-transit scatter. Only `QUALITY = 0` cadences with finite flux and pointing are fitted; missing (data-gap) and manual-exclude cadences are counted in the `in_transit` audit blocks. This is a first-pass localisation screen; it does not change labels.

9. **Single-transit and long-period search (all cached sectors, no period assumed):** every cached 2-minute sector of the 163 flagged stars (799 sectors, 12.3 million cadences) is detrended with a long 1.8-day masked Savitzky–Golay filter (5 passes; gaps > 0.4 d split the curve) and scanned with a box matched filter over 0.96–12 hour durations; peaks need matched-filter SNR ≥ 4.5 and a positive box depth in the standard 0.75-day flattened residual. The top 6 peaks per sector and the overall top 15 are kept, with at most 15 fitted per star, each with a trapezoid plus a linear baseline (≥ 60% coverage, both wings present). Events at local SNR ≥ 7 are compared with the main signal, the refined extension ephemeris, every extension candidate and every BLS peak at primary and secondary phase (584 of 649 events match) and classified in priority order: existing signal → common-mode suspect (≥ 3 distinct non-known stars within ±0.5 d in one sector; 9 events) → trend suspect (no matching positive dip in the standard residual; 20 events) → off-target blend (centroid > 4σ and > 0.02 px; 0 events) → dip on a known object (35 events) → eclipsing-binary-like dip (0 events) → single-transit candidate (**1 event: OSO-050**, Sector 5, BJD 1444.062, 6.94 h, 881 ± 37 ppm, SNR 23.6, implied radius 0.21 R♃ if on target). Clean unmatched events on the same star (SNR ≥ 7, residual and centroid checks passed, no ephemeris match) are paired across sectors to test every alias P = Δt/n ≥ 20 d with duration ratio ≤ 1.8 and depth agreement ≤ max(3σ, 35%); predicted epochs inside data coverage must show a dip, and one missing epoch refutes the alias. Pairs with ≥ 1 extra consistent epoch are "supported", others "pair only". Two pairs pass the cuts (OSO-091 at 23.0 d and OSO-136 at 35.5 d) and both are refuted by covered epochs with no dip, so there are **0 new long-period candidates**. Injected single dips of 300/600/1200/2400 ppm were recovered in 0.0%/9.2%/32.5%/46.7% of 120 trials each (clean 0.0%/9.2%/30.8%/45.0%); shallow single dips are therefore incomplete. Only the 163 flagged stars' 799 cached sectors were scanned; the 193 unflagged survey stars were not. This stage does not change the 163 periodic-search labels.

10. **Global period-alias and harmonic search (29 inconsistent signals):** every cached sector of the 29 stars labelled `inconsistent_signal` (147 sectors, 2.26 million cadences) is stitched. A global Lomb–Scargle periodogram of the raw flux on 20-minute bins over 0.05–30 d and a per-sector Fourier fit (fundamental + 4 harmonics) detect coherent variability (power ≥ 0.20, median sector amplitude ≥ 1000 ppm, explained scatter ≥ 50%, phase scatter ≤ 45°, amplitude in ≥ 60% of sectors). Separately, 3,458 periods — the stored signal, survey LS period, global peak and top five BLS peaks, with ratios ×2, ×3, ×4, ÷2, ÷3, ÷4, 3/2, 2/3 and window aliases |1/P ± m/T| for T = 1, 13.7, 27.4 and 365.25 d, m = 1, 2, within [max(0.2 d, 1.3 signal duration), baseline/2.05] — are refined on 10-minute binned residuals and measured epoch by epoch. A period passes only with ≥ 3 covered and ≥ 3 detected epochs (detection fraction ≥ 0.25), depth SNR ≥ 7, no depth scatter, odd/even or sector mismatch, duration ≤ 0.45 P, no off-phase dip at SNR ≥ 5 and depth ≥ 15% of the primary, and capture of ≥ 80% of the original detected dips at primary or secondary phase; candidates within 0.5% of the stored period are excluded. Result: **0 consistent periods, 12 resolved as coherent stellar variability, 17 unresolved** (including **OSO-045 / TIC 78055898 at 4.0194 d** variability; its 12.9936 d transit ephemeris is not supported). This diagnostic stage does not change any label and no candidate is confirmed.

11. **Follow-up dossiers (planet candidates only):** for each of the 6 planet candidates, transits are predicted over a 365-day window from the stored ephemeris (t₀ in BTJD converted from TDB to UTC) and screened at nine approximate observatory sites; a transit is observable when the target altitude is ≥ 30° and the Sun altitude is ≤ −12° at predicted mid-transit. Up to 8 next observable transits are listed per candidate with per-site counts, next dates and maximum altitudes. Stellar mass is estimated from TIC log g and radius; the circular, edge-on RV semi-amplitude K is computed for 1 M⊕, 10 M⊕ and 1 M♃, and epochs for a 5σ detection of 10 M⊕ at 1.5 m/s per-epoch precision are estimated (recommend max(12, 2N) spectra). Imaging needs combine Gaia RUWE > 1.4, Gaia neighbours within 21″ (ΔG < 6 flagged), VSX/ASAS-SN variables inside the pixel, centroid warnings and the pixel-level verdict, against a benchmark of Δmag ≥ 5 at 0.1–1.5″ plus wide-field imaging to 21″. In the committed window (2026-12-30 00:00 UTC + 365 d) 1,227 transits are predicted and 617 are observable; every candidate has at least one observable transit. These dossiers are planning aids: they schedule no observations and confirm no planet.

12. **Validation:** the positive control recovers 4 of 5 known TOIs in one sector; single-sector injection–recovery finds 5/8, 8/8 and 8/8 signals at 300, 600 and 1200 ppm. The multi-year stage injects 256 known-ephemeris signals into four real four-sector light curves (5.8–8.0 yr): planets at 300/600/1200 ppm give 43/48 (89.6%) labelled planet candidates and 46/48 detected; binary false positives (secondary eclipse, odd/even, V-shape) at 3000/6000/12000 ppm give 101/144 labelled eclipsing binaries and 118/144 not labelled planets; blend false positives with a depth × 3 px centroid shift give 30/64 labelled blends and 32/64 not labelled planets, because the 3000–6000 ppm shifts (0.009–0.018 px) fall below the 0.02 px hard threshold. Rates by depth, period bin and covered-transit count are published in `results/validation.json`, `results/summary.json` and on the dashboard.

### Global period-alias and harmonic search

The extended-baseline stage refines each 54-day period only within ±1.5% in frequency, so a signal at a harmonic, submultiple or sampling-window alias stays out of reach. `python -m oso aliassearch` re-searches the 29 stars labelled `inconsistent_signal` over every cached sector (147 sectors, 2,256,953 cadences, baselines 52 d–8.0 yr) without that restriction. It first tests coherent smooth variability: a global Lomb–Scargle periodogram of the raw flux on 20-minute bins over 0.05–30 d (frequency step 1/(5 × baseline), fine peak refinement) and a per-sector Fourier series (fundamental + 4 harmonics) at the top period. A star passes when the power at that period is ≥ 0.20, the median sector amplitude ≥ 1000 ppm, the fit explains ≥ 50% of the raw scatter, the per-sector phase scatter is ≤ 45°, and ≥ 60% of sectors (minimum 2) show the amplitude. Separately, 3,458 periods built from the stored signal, the survey LS period, the global peak and the top five BLS peaks — ratios ×2, ×3, ×4, ÷2, ÷3, ÷4, 3/2 and 2/3 and sampling-window aliases |1/P ± m/T| for T = 1, 13.7, 27.4 and 365.25 d (m = 1, 2) — are refined on 10-minute binned residuals with the same phase-coherent local BLS, then measured epoch by epoch. A period passes only with ≥ 3 covered and ≥ 3 detected epochs (detection fraction ≥ 0.25), depth SNR ≥ 7, no depth scatter, odd/even or sector mismatch, duration ≤ 0.45 P, no significant dip at non-half orbital phases (SNR ≥ 5 and depth ≥ 15% of the primary), and capture of ≥ 80% of the original detected dips at primary or secondary phase; candidates within 0.5% of the stored period are excluded. This is a diagnostic stage: no star label changes and no candidate is a confirmed planet.

| Outcome (29 inconsistent signals) | Stars |
| --- | ---: |
| Resolved as a consistent new alias/harmonic period | **0** |
| Resolved as coherent periodic stellar variability | **12** |
| Unresolved (neither test passed) | **17** |

**OSO-045 · TIC 78055898** is resolved as coherent variability at **4.0194 d** (Lomb–Scargle power 0.644; median sector amplitude 34,021 ppm; 94.3% of the raw scatter explained; per-sector phase scatter 13.2°; amplitude in 5 of 6 sectors, with the median sector scatter falling from 29,380 to 5,275 ppm). Its stored 12.9936-day BLS signal fails epoch and sector consistency, and none of the 126 alias or harmonic periods tested passed. The 12.99-day dips are not supported; the star keeps the label `inconsistent_signal` and is not a planet. The other 11 variability solutions are OSO-039, OSO-040, OSO-043, OSO-044, OSO-049, OSO-051, OSO-055, OSO-058, OSO-060, OSO-061 and OSO-062; their fitted periods are the same as the stored period (2), half-period aliases (2), a 3× harmonic multiple (OSO-060) or unrelated (6). `oso aliassearch` reads the cached sectors (no network), writes `results/aliassearch.json` and copies it to `web/public/data/`; without `--force` it reuses a cached file only when the stored method string, settings and ordered star IDs still match (and restores the web copy if missing or stale), `--limit N` writes only `results/aliassearch.limitN.json`, and `--force` recomputes. The full run took 183 s with 4 workers.

Exact thresholds, the full rule list and caveats are in [docs/METHODS.md](docs/METHODS.md) and on the dashboard's `/methods` page.

## Data sources and attribution

* TESS SPOC 2-minute PDCSAP light curves and Sector 108/109 target lists — MAST / MIT TESS Science Office. Extra sectors for flagged stars: all other public SPOC 2-minute sectors found on MAST (sectors 4–8, 31–34, 61, 87–88, 98, 106–107 in this run; 0–6 extra light curves per star).
* TESS SPOC 2-minute target pixel files (TPFs) for the 6 planet candidates (28 sector files) — MAST public S3 bucket (`tess/public/tid/...`).
* Follow-up dossiers use the stored ephemerides, catalogue checks and pixel-level results above; observatory coordinates are approximate site values entered in `oso/dossiers.py`, and altitude/azimuth transforms use the IERS tables bundled with astropy (offline, no network). Weather, moonlight and telescope availability are not modelled.
* NASA Exoplanet Archive (TOI table and `pscomppars` confirmed-planet table) and ExoFOP-TESS — Caltech/IPAC.
* Gaia DR3 neighbours (`I/355/gaiadr3`), variability classes (`I/358/vclassre`) and eclipsing binaries (`I/358/veb`) — ESA Gaia, via the VizieR CfA mirror (ESA TAP as fallback).
* AAVSO VSX and ASAS-SN Variable Stars Catalogue (`II/366/catv2021`) — via VizieR.
* Catalogue snapshot taken 2026-12-27 (TOI table max release 2026-12-13).

This is an independent research and education project. It is not affiliated with or endorsed by NASA, MIT, ESA, the Exoplanet Archive, AAVSO or the Gaia collaboration. Data belong to their archives and teams.

## What would settle a candidate

A planet candidate needs: (1) full pixel-level PRF and centroid analysis to confirm the dip is on the target star — the first-pass TPF difference-image screen (`oso pixel`) now exists, but OSO-001 is inconclusive at pixel level and an `on_target` verdict is not a confirmation; (2) spectroscopy or multi-band photometry for the stellar parameters and true radius; (3) radial-velocity monitoring to measure mass and rule out stellar companions; (4) continued monitoring and independent re-detection. An extended TESS baseline confirms that a dip repeats at a coherent period and depth across years, but it cannot by itself confirm a planet. The per-candidate follow-up dossiers on `/followup` list the next observable transit dates, observatory visibility and the radial-velocity and imaging work needed for each of the 6 planet candidates; they are planning aids, not observations. The single-transit candidate OSO-050 (Sector 5, 881 ppm, 6.94 h) needs the same follow-up: a pixel-level centroid test at that epoch and radial-velocity monitoring to rule out a blend or a stellar event. Eclipse and variability candidates need the same kind of confirmation before being reported as new objects. No signal in this repository has been confirmed.
