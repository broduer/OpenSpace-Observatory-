"""Project-wide configuration for the OSO pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CATALOG_DIR = DATA_DIR / "catalogs"
CACHE_DIR = DATA_DIR / "cache"
RESULTS_DIR = ROOT / "results"
WEB_DATA_DIR = ROOT / "web" / "public" / "data"

# TESS archives that are reachable without credentials.
MAST_API = "https://mast.stsci.edu/api/v0/invoke"
MAST_DOWNLOAD = "https://mast.stsci.edu/api/v0.1/Download/file"
TESS_S3 = "https://stpubdata.s3.us-east-1.amazonaws.com"
TESS_MIT_TARGET_LIST = "https://tess.mit.edu/public/target_lists/2m/all_targets_S{sector}_v1.csv"
TESS_BULK_SCRIPT = (
    "https://archive.stsci.edu/missions/tess/download_scripts/sector/"
    "tesscurl_sector_{sector}_lc.sh"
)
EXOPLANET_TAP = "https://exoplanetarchive.ipac.caltech.edu/TAP/sync"
GAIA_TAP = "https://gea.esac.esa.int/tap-server/tap/sync"
VIZIER_ASU = "https://vizier.cfa.harvard.edu/viz-bin/asu-tsv"
EXOFOP_TARGET = "https://exofop.ipac.caltech.edu/tess/target.php?id={tic}"


@dataclass
class SurveyConfig:
    """Settings for one reproducible survey run."""

    name: str = "OSO-TESS-S109-v1"
    primary_sector: int = 109
    companion_sector: int = 108
    latest_sector: int = 109
    # Sample definition (target list magnitudes, then TIC header cuts).
    tmag_min: float = 7.0
    tmag_max: float = 11.5
    teff_min: float = 4300.0
    teff_max: float = 6800.0
    logg_min: float = 3.9
    radius_min: float = 0.4
    radius_max: float = 1.8
    sample_size: int = 600
    selection_seed: int = 20261227
    exclude_known_toi: bool = True
    exclude_known_planets: bool = True
    # Transit search.
    pmin: float = 0.5
    pmax: float = 13.0
    pmax_followup: float = 20.0
    followup_min_snr: float = 7.0
    max_vet_workers: int = 6
    durations: tuple[float, ...] = (0.03, 0.045, 0.065, 0.09, 0.125, 0.17, 0.23, 0.30)
    frequency_factor: float = 2.0
    # Follow-up re-search on the 54-day stitched baseline uses three durations
    # (1.9-6.5 h, well matched to FGK-dwarf transits at 13-20 d) and the survey
    # frequency factor; the original survey peak is always evaluated as well.
    followup_durations: tuple[float, ...] = (0.08, 0.15, 0.27)
    followup_frequency_factor: float = 2.0
    oversample: int = 5
    peak_min_snr: float = 6.5
    flatten_window_days: float = 0.75
    min_clean_points: int = 3000
    # Candidate thresholds (calibrated in docs/METHODS.md and validate.py).
    detection_snr: float = 7.5
    strong_snr: float = 10.0
    moderate_snr: float = 8.5
    max_planet_depth: float = 0.03
    max_planet_radius_rjup: float = 2.5
    odd_even_sigma_max: float = 3.5
    odd_even_frac_max: float = 0.15
    # A phase-0.5 secondary eclipse counts as stellar (hard EB indicator) when it
    # is both significant (>4 sigma) and deeper than 5% of the transit depth:
    # a planet's thermal emission in the TESS band is only a few percent of its
    # transit depth at most. An off-phase scan dip needs >= 8 sigma to count.
    secondary_snr_max: float = 4.0
    secondary_ratio_max: float = 0.05
    secondary_scan_snr_hard: float = 8.0
    centroid_sigma_max: float = 4.0
    ingress_frac_max: float = 0.38
    neighbor_flux_ratio_max: float = 0.05
    max_workers: int = 2

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


DEFAULT_CONFIG = SurveyConfig()


def ensure_dirs() -> None:
    for path in (DATA_DIR, CATALOG_DIR, CACHE_DIR, RESULTS_DIR, WEB_DATA_DIR):
        path.mkdir(parents=True, exist_ok=True)
