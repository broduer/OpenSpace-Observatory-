# OpenSpace Observatory (OSO)

A public-data transit and variability search of **356 nearby FGK stars in TESS Sectors 108 and 109**, with the **163 flagged stars re-vetted on every other public 2-minute SPOC sector** (baselines up to ~8 years), built with a reproducible Python pipeline, a Next.js dashboard, and a separate catalogue of confirmed planets discovered in 2025–2026.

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

**Former top candidate downgraded:** TIC 682491 (54-day OSO-001, P = 17.07 d, two transits) is now **OSO-050, inconsistent_signal**, after Sectors 5, 32, 106 and 107 added transits whose depths do not agree across epochs or sectors. In total 33 stars with extra sectors changed label: 18 eclipsing-binary candidates and 3 weak signals became inconsistent signals, 3 inconsistent signals became weak signals, 2 inconsistent signals became planet candidates (TIC 121589312, TIC 441507299) and 2 planet candidates became inconsistent signals (TIC 682491, TIC 229080275); single targets moved eclipsing binary → planet (TIC 33552799), weak → eclipsing binary (TIC 206712210), planet → variable (TIC 51926419), eclipsing binary → weak (TIC 30927998) and planet → weak (TIC 49614495). The current coherence rules were also applied to the 11 stars with no extra sectors, which changed no labels but capped four old strong binaries (OSO-018 to OSO-020 and OSO-027) at low confidence.

### Notable eclipsing-binary candidates (not planets)

* **OSO-007 · TIC 178352046** — P = 5.7799 d, 3.7% deep primary, BLS SNR 702, 27 transits across 7 sectors spanning 8 years; deep transit plus an off-phase secondary dip. The 54-day period (5.78004 d) was slightly off and made Sector 5 look inconsistent; the refined period restores coherent depths across all sectors (only a mild depth-scatter warning remains).
* **OSO-008 · TIC 279537689** — P = 23.236 d, 6.4% deep, SNR 558, two transits: V-shaped, large implied radius and a phase-0.5 secondary eclipse.
* **OSO-009 to OSO-015** — seven moderate-confidence binaries (P = 0.60–15.5 d, depths 0.04–3.65%, 2–131 transits), kept moderate only when depths are consistent across epochs and sectors; repeated secondary eclipses, deep primaries or V-shapes rule them out as planets.
* **OSO-017 · TIC 672624**, **OSO-021 · TIC 32498273** (both strong in the 54-day run) and **OSO-022 · TIC 100656225** keep their binary indicators but drop to **low** confidence because depths or shapes change between epochs or sectors. **OSO-018 to OSO-020** and **OSO-027** have no extra sectors and are also capped at low under the consistency rule.
* **OSO-045 · TIC 78055898** (formerly a single-transit EB candidate) shows deep eclipse-like dips at six or more epochs with no single period fitting them all; it is reported as an inconsistent signal, not an eclipsing binary. Its true period remains unresolved.

The full vetted table, with every flag and catalogue check, is in `results/candidates.csv` / `results/candidates.json` and on 163 static pages of the dashboard (`/candidates/OSO-001` … `/candidates/OSO-163`). The complete pre-extension 54-day records are kept in `results/vetted_54d.json`.

### Validation of the search code

From `results/validation.json`:

* **Positive control:** 4 of 5 known TOIs re-detected at the known period within 2% in a single sector (TOIs 495.01, 2768.01, 418.01, 423.01). The miss, TOI 880.02 (TIC 34077285, P = 2.574 d), has a stronger 6.39 d signal in the same data that wins the periodogram.
* **Injection–recovery** into real cleaned light curves: 300 ppm → 5/8 recovered, 600 ppm → 8/8, 1200 ppm → 8/8. Shallow planets near the noise floor can be missed.

### Confirmed planets discovered by others in 2025–2026

The `/worlds` page lists **645 confirmed planets** with discovery year 2025 or 2026 in the NASA Exoplanet Archive (archive `disc_year`: 246 in 2025, 399 in 2026), out of 6,488 confirmed planets in the archive snapshot. **None was discovered by this project.** They are included as context and are credited to the teams and facilities that found them (TESS, Gaia, JWST, ground-based surveys and others).

## The dashboard

A Next.js 16 app in `web/` shows the results honestly and interactively:

* **`/`** — survey overview: headline counts, highlighted planet candidate with a phase-folded transit chart, an interactive sky map of all 356 stars, a filterable/searchable candidate table (20 rows at a time) with sectors and baseline shown for each target, an **Extended baseline** section (extra light curves, baseline reach, label changes), validation results, and a preview of the 2025–2026 confirmed-planet catalogue.
* **`/worlds`** — searchable, sortable catalogue of the 645 confirmed planets, with method and facility filters.
* **`/methods`** — pipeline stages (including the extended-baseline re-check), validation, exact classification thresholds, data sources and caveats.
* **`/candidates/[id]`** — one report per vetted target: **Extended baseline check** panel (54-day vs extended period, transits before/after, candidate periods evaluated), light-curve tabs (transit zoom, full orbit, time series), vetting tests, flags, other periods evaluated, catalogue checks, Gaia neighbours, data links and previous/next navigation.

## Repository layout

```
oso/                    Python package (pipeline)
  catalog.py            catalogue downloads and TIC/position matching
  tess.py               light-curve download, cleaning, detrending, stitching, cache
  transit.py            BLS search, per-transit vetting, trapezoid fit, centroid, duration, modulation
  variability.py        Lomb-Scargle variability search
  followup.py           VSX/ASAS-SN/Gaia (VizieR)/ExoFOP cross-checks
  extension.py          other-sector discovery, stitching, 3-pass ephemeris refinement and re-vetting
  classify.py           explicit rule-based labels, flags and implied radii
  pipeline.py           prepare → survey → vet → report orchestration
  validate.py           positive control and injection-recovery
  report.py             results/ and web/public/data/ exports
  cli.py                `python -m oso {prepare,survey,vet,extend,validate,report,all}`
docs/METHODS.md         full methodology, thresholds, validation and limitations
results/                generated results (JSON/CSV): summary, candidates, recent planets,
                        validation, survey raw records, vetted raw records (extended), 54-day
                        backup (vetted_54d.json), target tables
web/                    Next.js dashboard (static export of all pages at build time)
web/public/data/        JSON/CSV payloads copied by `oso report`
tests/test_oso.py       43 unit tests (unittest)
data/cache/             downloads and caches (git-ignored, rebuilt by the pipeline):
                        proc/tic_{tic}_s{sector}.npz, ext/sectors/tic_{tic}.json by MAST
                        discovery, ext/tic_{tic}.json extension records, ext_sectors_probe.json
```

## Run it

Python 3.12 was used (requirements pin astropy 8.0.3, numpy 2.5.5, scipy 1.18.1, pandas 2.3.3).

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt

.venv/bin/python -m oso prepare    # catalogues + sample selection (network)
.venv/bin/python -m oso survey     # BLS + variability search, 356 stars (network, resumable)
.venv/bin/python -m oso validate   # positive control + injection-recovery
.venv/bin/python -m oso vet        # full follow-up of 163 flagged stars (network, resumable)
.venv/bin/python -m oso extend     # re-vet flagged stars on all other public TESS sectors
.venv/bin/python -m oso report     # write results/ and web/public/data/

.venv/bin/python -m unittest tests.test_oso     # 43 tests
```

Every full `oso vet` run writes the 54-day results to both `results/vetted_raw.json` and the backup `results/vetted_54d.json`; `oso extend` always reads that backup (and refuses to start if it is missing while `vetted_raw.json` already holds extended records), discovers and downloads all extra public SPOC 2-minute sectors for the flagged stars (network, resumable), refines and re-vets each target, and rewrites `results/vetted_raw.json`. `oso all` runs prepare, survey, vet, extend, validate and report. Dashboard:

```bash
cd web
npm install
npm run build
npm run start        # serves http://localhost:3000 (use `npm run dev` for development)
```

The pipeline caches catalogue files, processed light curves, Gaia lookups, survey results, vetting results and extension results under `data/cache/`. Re-running `vet` or `extend` without `--force` reuses successful cached targets; pass `--force` to recompute.

## Method summary

1. **Sample:** MIT 2-minute target lists of Sectors 108 and 109 → stars in both → Tmag 7–11.5 and not known TOI/planet hosts → FITS headers read by HTTP Range request → FGK dwarfs (Teff 4300–6800 K, log g ≥ 3.9, R 0.4–1.8 R☉). All 356 that pass are used.
2. **Light curves:** SPOC PDCSAP from the public MAST S3 bucket; QUALITY = 0; 6σ positive-outlier and catastrophic-dip clipping; robust Savitzky–Golay detrending (0.75 d window) with transit/flare masking; the two sectors are stitched into a 54-day curve.
3. **Search:** astropy BLS on the primary sector (0.5–13 d, 8 durations) plus a follow-up search on the stitched curve (0.5–20 d, 3 durations, 2P and P/2 harmonics, and the original survey peak); 20-minute-binned Lomb–Scargle from 0.05 d to half the baseline. A star is flagged at BLS SNR ≥ 7.0 or strong variability (FAP < 1e-6, power > 0.1, amplitude > 1200 ppm), giving 163 stars.
4. **Vetting:** per-transit depths, odd/even test, secondary-eclipse search at phase 0.5 and over up to 71 phases (0.15–0.85, kept at least 2.5 durations clear of the primary), out-of-transit folded-curve modulation, trapezoid shape fit, photocenter shift, Keplerian duration check and per-sector depth consistency.
5. **Extended baseline:** for every flagged star, all other public SPOC 2-minute sectors (1–107) are looked up on MAST, cleaned and flattened with the same code and stitched with Sectors 108 and 109 (473 extra light curves for 152 stars; 11 stars have none and keep their 54-day result; 7 stars with extra sectors had no transit-shaped candidate to refine and keep their variability or known-object classification). Every 54-day candidate period — primary, 2× primary, alternates and top follow-up BLS peaks — is refined with a three-pass local BLS (coarse 1/(5T), fine, then ultra-fine so phase holds to 5% of a duration across the full baseline, capped at 161 steps). The candidate with at least two individually detected epochs and the highest mean-depth significance wins; if none is detected, the refined old ephemeris is still tested when two or more predicted transits have data. The chosen ephemeris is re-vetted with every test in step 4 and re-classified. 924 candidate periods were evaluated across 145 stars and 33 labels changed.
6. **Catalogue checks:** NASA Exoplanet Archive TOI and confirmed-planet tables (TIC + 25″), AAVSO VSX (30″), ASAS-SN (45″), Gaia DR3 neighbours (40″, with crowding and RUWE), Gaia DR3 variability classes and eclipsing-binary membership via VizieR, and ExoFOP-TESS TOI/CTOI/planet counts.
7. **Labels:** fixed rules in priority order — known object → already reported candidate → eclipsing binary candidate (strong / moderate / low) → blend candidate → inconsistent signal → planet candidate (strong / moderate / low) → variable candidate → weak signal. Eclipsing-binary candidates need at least two transits and consistent depths/shapes for "moderate" or "strong"; signals whose depth or shape is inconsistent across epochs or sectors are capped at low (binary) or become inconsistent signals. A star needs at least two sectors for a strong planet candidate, and signals that change depth by more than 25% RMS (reduced χ² > 5) or show out-of-transit folded modulation fail the strong/moderate planet tests. Every firing test adds a flag with its measured value.

Exact thresholds, the full rule list and caveats are in [docs/METHODS.md](docs/METHODS.md) and on the dashboard's `/methods` page.

## Data sources and attribution

* TESS SPOC 2-minute PDCSAP light curves and Sector 108/109 target lists — MAST / MIT TESS Science Office. Extra sectors for flagged stars: all other public SPOC 2-minute sectors found on MAST (sectors 4–8, 31–34, 61, 87–88, 98, 106–107 in this run; 0–6 extra light curves per star).
* NASA Exoplanet Archive (TOI table and `pscomppars` confirmed-planet table) and ExoFOP-TESS — Caltech/IPAC.
* Gaia DR3 neighbours (`I/355/gaiadr3`), variability classes (`I/358/vclassre`) and eclipsing binaries (`I/358/veb`) — ESA Gaia, via the VizieR CfA mirror (ESA TAP as fallback).
* AAVSO VSX and ASAS-SN Variable Stars Catalogue (`II/366/catv2021`) — via VizieR.
* Catalogue snapshot taken 2026-12-27 (TOI table max release 2026-12-13).

This is an independent research and education project. It is not affiliated with or endorsed by NASA, MIT, ESA, the Exoplanet Archive, AAVSO or the Gaia collaboration. Data belong to their archives and teams.

## What would settle a candidate

A planet candidate needs: (1) pixel-level centroid and difference-imaging checks to confirm the dip is on the target star; (2) spectroscopy or multi-band photometry for the stellar parameters and true radius; (3) radial-velocity monitoring to measure mass and rule out stellar companions; (4) continued monitoring and independent re-detection. An extended TESS baseline confirms that a dip repeats at a coherent period and depth across years, but it cannot by itself confirm a planet. Eclipse and variability candidates need the same kind of confirmation before being reported as new objects. No signal in this repository has been confirmed.
