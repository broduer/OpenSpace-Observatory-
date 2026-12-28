export type Flag = { code: string; severity: "hard" | "warning" | "info" | string; detail: string };

export type Signal = {
  period_days: number | null;
  t0: number | null;
  duration_hours: number | null;
  bls_depth_ppm: number | null;
  depth_ppm: number | null;
  depth_err_ppm: number | null;
  snr: number | null;
  n_transits: number | null;
  n_odd: number | null;
  n_even: number | null;
  odd_depth_ppm: number | null;
  even_depth_ppm: number | null;
  odd_even_sigma: number | null;
  odd_even_fraction: number | null;
  depth_chi2_red: number | null;
  shape_depth_ratio?: number | null;
  amplitude_ppm?: number | null;
  power?: number | null;
  fap?: number | null;
};

export type Shape = {
  ok?: boolean;
  shift?: number;
  depth?: number;
  t14?: number;
  t23?: number;
  flat_frac?: number;
  ingress_frac?: number;
  rchi2?: number;
  n_points?: number;
} | null;

export type Secondary = {
  phase?: number | null;
  depth?: number | null;
  depth_err?: number | null;
  snr?: number;
  depth_half?: number | null;
  err_half?: number | null;
  snr_half?: number;
} | null;

export type Centroid = {
  dx?: number;
  dy?: number;
  dx_err?: number;
  dy_err?: number;
  significance?: number;
  n_transits?: number;
} | null;

export type Keplerian = {
  stellar_mass_msun?: number;
  a_over_rstar?: number;
  expected_t14_days?: number;
  observed_t14_days?: number;
  duration_ratio?: number | null;
} | null;

export type VsixRow = {
  name: string;
  type: string;
  period_days: number | null;
  max_mag?: number | null;
  min_mag?: number | null;
  ra?: number | null;
  dec?: number | null;
  separation_arcsec: number | null;
};

export type AsassnRow = {
  name: string;
  type: string;
  period_days: number | null;
  amplitude_mag?: number | null;
  vmag?: number | null;
  tic?: number | null;
  tic_match?: boolean;
  separation_arcsec: number | null;
};

export type GaiaSource = {
  source_id: number;
  ra: number;
  dec: number;
  separation_arcsec: number;
  g_mag: number | null;
  bp_mag?: number | null;
  rp_mag?: number | null;
  parallax_mas?: number | null;
  pmra?: number | null;
  pmdec?: number | null;
  ruwe?: number | null;
  delta_g?: number | null;
};

export type GaiaNeighbors = {
  target: GaiaSource | null;
  neighbors: GaiaSource[];
  crowding_ratio_21: number | null;
  close_neighbor_risk: boolean;
  risk_reason: string | null;
  n_sources: number;
} | null;

export type Exofop = {
  url?: string;
  ok: boolean;
  tois: number | null;
  ctois: number | null;
  planets: number | null;
  stellar_companions?: number | null;
  has_any?: boolean;
  error?: string;
} | null;

export type Known = {
  target?: {
    is_toi_host?: boolean;
    is_planet_host?: boolean;
    toi?: Array<Record<string, unknown>>;
    planets?: Array<Record<string, unknown>>;
  };
  coordinate_matches?: { toi?: Array<Record<string, unknown>>; planets?: Array<Record<string, unknown>> };
  vsx?: VsixRow[];
  asassn?: AsassnRow[];
  gaia_neighbors?: GaiaNeighbors;
  exofop?: Exofop;
};

export type LightCurveExport = {
  bins_full: { phase: number[]; ppm: number[]; err_ppm: number[] };
  bins_zoom: { phase: number[]; ppm: number[]; err_ppm: number[] };
  zoom_half_days: number;
  scatter_phase: number[];
  scatter_ppm: number[];
  time_days: number[];
  time_ppm: number[];
};

export type Alternate = {
  period_days: number;
  snr: number | null;
  depth_ppm: number | null;
  n_transits: number | null;
  odd_even_sigma: number | null;
  secondary_snr_half: number | null;
  ingress_frac: number | null;
  base_period_days?: number;
  bls_snr?: number | null;
  n_detections?: number | null;
  source?: string;
};

export type ExtensionCandidate = {
  base_period_days: number;
  period_days: number;
  t0: number;
  duration_hours: number;
  bls_depth_ppm: number | null;
  bls_snr: number | null;
  depth_ppm: number | null;
  depth_err_ppm: number | null;
  depth_snr: number | null;
  n_transits: number | null;
  n_detections: number | null;
  depth_chi2_red: number | null;
  depth_rms_fraction: number | null;
  odd_even_sigma: number | null;
  source: string;
  chosen: boolean;
};

export type Extension = {
  status: "ok" | "not_covered" | "no_extra_sectors" | "no_transit_candidate" | "error" | string;
  note?: string;
  mode?: string;
  error?: string;
  extra_sectors?: number[];
  extra_sectors_expected?: number[];
  extra_failed?: Array<{ sector: number | null; error: string; stage?: string }>;
  n_extra_sectors?: number;
  n_extra_sectors_expected?: number;
  all_sectors?: number[];
  n_sectors?: number;
  n_points_extended?: number;
  baseline_days_extended?: number;
  baseline_years_extended?: number;
  initial?: {
    label?: string | null;
    confidence?: string | null;
    period_days?: number | null;
    t0?: number | null;
    duration_hours?: number | null;
    snr?: number | null;
    depth_ppm?: number | null;
    n_transits?: number | null;
    sectors_used?: number[] | null;
    baseline_days?: number | null;
  };
  refined?: {
    period_days: number;
    period_change_fraction: number | null;
    t0: number;
    duration_hours: number;
    bls_depth_ppm: number | null;
    bls_snr: number | null;
    depth_ppm: number | null;
    depth_err_ppm: number | null;
    depth_snr: number | null;
    n_transits: number | null;
    n_detections: number | null;
    depth_chi2_red: number | null;
    depth_rms_fraction: number | null;
    source?: string;
    base_period_days?: number;
  };
  transits_initial?: number | null;
  transits_extended?: number | null;
  new_transits?: number | null;
  candidates_evaluated?: ExtensionCandidate[];
};

export type Candidate = {
  id: string;
  tic: number;
  status: string;
  label: string;
  confidence: string;
  reason: string;
  flags: Flag[];
  signal: Signal;
  shape: Shape;
  secondary: Secondary;
  centroid: Centroid;
  keplerian: Keplerian;
  planet_if_on_target: { radius_rearth: number | null; radius_rjup: number | null };
  known: Known;
  gaia_variability: { classes: Array<{ classifier?: string; class?: string; score?: number | null }>; eclipsing_binary: boolean } | null;
  stellar: {
    ra: number;
    dec: number;
    tmag: number | null;
    teff: number | null;
    logg: number | null;
    radius_rsun: number | null;
    parallax_mas: number | null;
  };
  sectors_used: number[];
  per_sector_lightcurves?: Array<{ sector: number; n_clean: number; raw_scatter_ppm: number; flat_scatter_ppm: number; baseline_days: number }>;
  baseline_days: number;
  n_points: number;
  extension?: Extension | null;
  bls?: { n_periods: number; sigma_ppm: number; peaks: Array<Record<string, number>> };
  alternates: Alternate[];
  variability?: Record<string, unknown> | null;
  ls: { period?: number | null; power?: number | null; fap?: number | null; amplitude_ppm?: number | null } | null;
  variability_candidate?: Record<string, unknown> | null;
  lightcurve: LightCurveExport | null;
  data_sources: string[];
  survey_snr?: number;
  survey_reason?: string | null;
  error?: string;
};

export type CandidateSlim = Pick<
  Candidate,
  "id" | "tic" | "label" | "confidence" | "reason" | "flags" | "signal" | "planet_if_on_target" | "stellar"
> & {
  flag_count: number;
  hard_flag_count: number;
  warning_flag_count: number;
  ingress_frac: number | null;
  centroid_sigma: number | null;
  secondary_snr_half: number | null;
  odd_even_sigma: number | null;
  ls_period: number | null;
  ls_amplitude_ppm: number | null;
  n_sectors: number;
  baseline_years: number | null;
  extended_status: string | null;
};

export type Summary = {
  generated_at: string;
  survey: {
    name: string;
    primary_sector: number;
    companion_sector: number;
    selection: {
      target_list_primary: number;
      lc_files_primary: number;
      target_list_companion: number;
      lc_files_companion: number;
      overlap_targets: number;
      excluded_known_toi_hosts_present: number;
      excluded_known_planet_hosts_present: number;
      after_tmag_and_known_cuts: number;
      headers_fetched: number;
      dwarf_parent_sample: number;
      selected_sample: number;
      cuts: Record<string, unknown>;
      catalogues: { toi_count: number; planet_count: number; toi_max_release_date: string | null; fetched_at: string };
    };
    search: {
      n_targets: number;
      n_ok: number;
      n_failed: number;
      n_with_bls_peak_ge_threshold: number;
      n_with_bls_peak_ge_followup?: number;
      n_with_ls_strong: number;
      n_with_ls_strong_power?: number;
      n_flagged_for_followup: number;
      max_bls_snr: number | null;
      median_bls_snr: number | null;
      median_clean_cadences: number | null;
      median_raw_scatter_ppm: number | null;
      median_flat_scatter_ppm: number | null;
      errors?: Array<{ tic: number; error: string }>;
    };
    followup: {
      n_vetted: number;
      n_vetted_ok: number;
      label_counts: Record<string, number>;
      confidence_counts: Record<string, number>;
      n_planet_candidates: number;
      n_eclipsing_binary_candidates: number;
      n_variable_candidates: number;
      extension?: {
        survey_sectors: number[];
        extra_sector_range: number[];
        n_targets: number;
        n_with_extra_sectors: number;
        n_without_extra_sectors: number;
        n_extra_light_curves: number;
        n_extra_light_curves_expected: number;
        n_extra_light_curves_failed: number;
        status_counts: Record<string, number>;
        n_revetted_extended: number;
        n_not_covered: number;
        n_no_transit_candidate: number;
        n_targets_more_transits: number;
        n_targets_fewer_transits?: number;
        n_new_transits: number;
        n_lost_transits?: number;
        n_net_transits?: number;
        n_ephemerides_refined: number;
        n_candidates_checked: number;
        n_periods_changed: number;
        n_labels_changed: number;
        label_changes: Array<{ id: string; tic: number; from: string; to: string; confidence: string }>;
        extra_sectors: number[];
        all_sectors: number[];
        median_baseline_years: number;
        max_baseline_years: number | null;
        n_targets_multi_year: number;
        total_light_curves: number;
      };
    };
  };
  catalogues: {
    snapshot: { toi_count: number; planet_count: number; toi_max_release_date: string | null; fetched_at: string };
    toi_dispositions: Record<string, number>;
    confirmed_planets_total: number;
    confirmed_planets_2025_2026: number;
    confirmed_planets_by_year_2025_2026: Array<{ year: number; count: number }>;
  };
  recent_planets_summary: {
    count: number;
    by_year: Array<{ year: number; count: number }>;
    by_facility: Array<{ facility: string; count: number }>;
    by_method: Array<{ method: string; count: number }>;
  };
  validation: {
    positive_control: { total: number; recovered: number } | null;
    injection_recovery: Array<{ depth_ppm: number; n: number; recovered: number; rate: number | null }> | null;
    generated_at?: string;
  } | null;
  data_sources: Array<{ name: string; archive: string; url: string; use: string }>;
  methods: string[];
  caveats: string[];
  disclaimer: string;
};

export type CandidatePayload = {
  generated_at: string;
  survey_name: string;
  counts: Record<string, number>;
  candidates: Candidate[];
};

export type RecentPlanet = {
  pl_name: string;
  hostname: string | null;
  tic: number | null;
  tic_id: string | null;
  gaia_dr3_id: string | null;
  ra: number | null;
  dec: number | null;
  disc_year: number | null;
  disc_facility: string | null;
  disc_instrument: string | null;
  discoverymethod: string | null;
  pl_orbper: number | null;
  pl_rade: number | null;
  pl_bmasse: number | null;
  pl_trandep: number | null;
  sy_dist: number | null;
  sy_tmag: number | null;
  sy_vmag: number | null;
  st_teff: number | null;
  st_rad: number | null;
  st_logg: number | null;
  disc_pubdate: string | null;
  disc_refname: string | null;
  archive_url: string;
};

export type RecentPlanetsPayload = {
  generated_at: string;
  source: string;
  note: string;
  year_from: number;
  count: number;
  by_year: Array<{ year: number; count: number }>;
  by_facility: Array<{ facility: string; count: number }>;
  by_method: Array<{ method: string; count: number }>;
  planets: RecentPlanet[];
};

export type MapTarget = {
  tic: number;
  ra: number;
  dec: number;
  tmag: number | null;
  teff: number | null;
  radius_rsun: number | null;
  top_snr: number | null;
  top_period_days: number | null;
  top_depth_ppm: number | null;
  ls_amplitude_ppm: number | null;
  ls_period_days: number | null;
  vetted: boolean;
  id: string | null;
  label: string | null;
  confidence: string | null;
  survey_reason: string | null;
};

export type ValidationCase = {
  tic: number;
  toi?: string;
  disposition?: string;
  tmag?: number;
  toi_period_days: number;
  toi_depth_ppm: number;
  matched_period_days?: number;
  period_rel_error?: number;
  matched_snr?: number;
  matched_depth_ppm?: number | null;
  depth_ratio?: number | null;
  recovered: boolean;
  error?: string;
  note?: string;
  injected_period_days?: number;
  injected_depth_ppm?: number;
  injected_duration_hours?: number;
  top_peak?: Record<string, number> | null;
  snr?: number | null;
};

export type ValidationPayload = {
  generated_at: string;
  pipeline: string;
  survey_name: string;
  positive_control: { method: string; summary: { total: number; recovered: number }; cases: ValidationCase[] };
  injection_recovery: {
    method: string;
    summary: Array<{ depth_ppm: number; n: number; recovered: number; rate: number | null }>;
    cases: ValidationCase[];
    runtime_s?: number;
  };
  notes: string[];
};
