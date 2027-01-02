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
    multi_year_injection?: ValidationMultiYearCompact | null;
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

export type ValidationRateRow = {
  n: number;
  recovered: number;
  rate: number | null;
  detected?: number;
  detection_rate?: number | null;
  rejected?: number;
  rejection_rate?: number | null;
  not_planet_candidate?: number;
  not_planet_candidate_rate?: number | null;
  label_counts?: Record<string, number>;
  depth_ppm?: number;
  period_bin?: string;
  period_min_days?: number;
  period_max_days?: number;
  transits_bin?: string;
  min_transits?: number;
  max_transits?: number | null;
  subtype?: string;
};

export type ValidationInjectionSummary = {
  overall: ValidationRateRow;
  by_depth: ValidationRateRow[];
  by_period: ValidationRateRow[];
  by_transits: ValidationRateRow[];
  by_subtype?: ValidationRateRow[];
};

export type ValidationPixelCase = {
  star_id: string;
  tic: number;
  period_bin: string;
  injected_period_days: number;
  injected_duration_hours: number;
  injected_depth_ppm: number;
  neighbor_offset_px: number;
  neighbor_direction: number[];
  sector: number;
  status: string;
  n_transits: number;
  n_in: number;
  target_y_px: number | null;
  target_x_px: number | null;
  depth_ppm: number | null;
  depth_err_ppm: number | null;
  depth_snr: number | null;
  offset_px: number | null;
  offset_err_px: number | null;
  offset_snr: number | null;
  diff_y_px: number | null;
  diff_x_px: number | null;
  verdict: string;
  pixel_recovered: boolean;
  centroid_label: string | null;
  centroid_recovered: boolean;
  centroid_rejected: boolean;
  noise_seed?: number;
  timedel_s?: number;
  neighbor_flux_ratio?: number;
  neighbor_in_transit_dimming_fraction?: number;
};

export type ValidationPixelOffsetStats = {
  n: number;
  nominal_offset_px: number;
  offset_px_min: number | null;
  offset_px_median: number | null;
  offset_px_max: number | null;
  offset_bias_px: number | null;
  offset_err_px_median: number | null;
  offset_snr_min: number | null;
  offset_snr_median: number | null;
  offset_snr_max: number | null;
  pull_median: number | null;
  pull_within_2sigma: number;
  pull_within_2sigma_rate: number | null;
};

export type ValidationPixelNull = {
  n: number;
  off_target_flags: number;
  off_target_rate: number | null;
  detected: number;
  detection_rate: number | null;
  abs_depth_snr_ge_3: number;
  depth_snr_min: number | null;
  depth_snr_median: number | null;
  depth_snr_max: number | null;
  offset_px_median: number | null;
  offset_px_max: number | null;
  offset_snr_median: number | null;
  offset_snr_max: number | null;
  verdict_counts?: Record<string, number>;
  cases?: Array<Record<string, unknown>>;
  runtime_s?: number;
};

export type ValidationPixelCalibration = {
  method?: string;
  offset_nominal_px?: number;
  offset_snr?: {
    off_target_idealized: ValidationPixelOffsetStats;
    off_target_noisy: ValidationPixelOffsetStats;
    on_target_idealized: ValidationPixelOffsetStats;
    on_target_noisy: ValidationPixelOffsetStats;
  };
  null?: ValidationPixelNull | null;
  caveat?: string;
};

export type ValidationPixelSummaryRow = {
  n: number;
  pixel_recovered: number;
  pixel_rate: number | null;
  centroid_recovered: number;
  centroid_rate: number | null;
  both_recovered: number;
  pixel_only_recovered: number;
  label_counts?: Record<string, number>;
  depth_ppm?: number;
  period_bin?: string;
  transits_bin?: string;
};

export type ValidationPixelSummary = {
  overall: ValidationPixelSummaryRow;
  by_depth: ValidationPixelSummaryRow[];
  by_period: ValidationPixelSummaryRow[];
  by_transits: ValidationPixelSummaryRow[];
};

export type ValidationPixelControlRow = {
  n: number;
  off_target_flags: number;
  off_target_rate: number | null;
  detected: number;
  detection_rate: number | null;
  depth_snr_min: number | null;
  offset_px_max: number | null;
  label_counts?: Record<string, number>;
  depth_ppm?: number;
};

export type ValidationPixelControls = {
  method?: string;
  overall: ValidationPixelControlRow;
  by_depth: ValidationPixelControlRow[];
};

export type ValidationPixelNoisyCheck = {
  method?: string;
  status?: string;
  seed?: number;
  sector?: number;
  n_cases?: number;
  cases?: ValidationPixelCase[];
  summary?: ValidationPixelSummary;
  controls?: ValidationPixelControls | null;
  runtime_s?: number;
  errors?: string[];
};

export type ValidationPixelRealNeighborCheck = ValidationPixelNoisyCheck & {
  flux_ratio?: number;
  seed_offsets?: { blend: number; controls: number };
};

export type ValidationBlendPixelCheck = {
  method?: string;
  status?: string;
  sector?: number;
  stars?: Array<{ id: string; tic: number; sector?: number; tpf?: string; n_points?: number; shape?: number[] }>;
  n_cases?: number;
  cases?: ValidationPixelCase[];
  summary?: ValidationPixelSummary;
  controls?: ValidationPixelControls | null;
  noisy_check?: ValidationPixelNoisyCheck | null;
  real_neighbor_check?: ValidationPixelRealNeighborCheck | null;
  calibration?: ValidationPixelCalibration | null;
  runtime_s?: number;
  errors?: string[];
};

export type ValidationBlindRow = {
  n: number;
  blind_period_recovered: number;
  blind_period_rate: number | null;
  period_within_2pct: number;
  period_within_2pct_rate: number | null;
  known_ephemeris_recovered: number;
  known_ephemeris_rate: number | null;
  both_recovered: number;
  blind_only_recovered: number;
  known_only_recovered: number;
  max_period_rel_error: number | null;
  period_bin?: string;
};

export type ValidationBlindDiscovery = {
  method?: string;
  status?: string;
  n_cases?: number;
  n_expected?: number;
  n_stars?: number;
  depths_ppm?: number[];
  period_bins?: string[];
  excluded_period_bins?: string[];
  summary?: { overall: ValidationBlindRow; by_period: ValidationBlindRow[] } | null;
  cases?: Array<Record<string, unknown>>;
  runtime_s?: number;
};

export type ValidationGlobalBlindRow = {
  n: number;
  recovered: number;
  rate: number | null;
  period_within_2pct: number;
  period_within_2pct_rate: number | null;
  max_period_rel_error: number | null;
  snr_min: number | null;
  snr_median: number | null;
  snr_max: number | null;
  period_bin?: string;
  period_min_days?: number;
  period_max_days?: number;
};

export type ValidationGlobalBlindComparison = {
  n: number;
  recovered: number;
  rate: number | null;
  previous_n: number;
  previous_recovered: number;
  previous_rate: number | null;
  previous_method?: string;
  same_cases?: boolean;
};

export type ValidationGlobalBlind = {
  method?: string;
  status?: string;
  n_cases?: number;
  n_expected?: number;
  n_stars?: number;
  depths_ppm?: number[];
  period_bins?: string[];
  excluded_period_bins?: string[];
  grid?: {
    pmin_days?: number;
    pmax_days?: number;
    bin_minutes?: number;
    durations_days?: number[];
    frequency_factor?: number;
    oversample?: number;
    trial_periods_per_case_min?: number | null;
    trial_periods_per_case_max?: number | null;
    total_trial_periods?: number;
    refine?: string;
  };
  summary?: {
    overall: ValidationGlobalBlindRow;
    by_period: ValidationGlobalBlindRow[];
    comparison_3_20: ValidationGlobalBlindComparison;
  } | null;
  cases?: Array<Record<string, unknown>>;
  runtime_s?: number;
};

export type ValidationNullThresholdRow = {
  threshold: number;
  n: number;
  n_above: number;
  rate: number | null;
};

export type ValidationNullGrid = {
  method?: string;
  status?: string;
  n_curves?: number;
  n_expected?: number;
  n_stars?: number;
  n_sectors?: number;
  n_with_peak?: number;
  grid?: {
    pmin_days?: number;
    pmax_days?: number;
    bin_minutes?: number;
    durations_days?: number[];
    frequency_factor?: number;
    oversample?: number;
    n_periods_min?: number | null;
    n_periods_max?: number | null;
    total_trial_periods?: number;
  };
  top_snr_min?: number | null;
  top_snr_median?: number | null;
  top_snr_max?: number | null;
  thresholds?: ValidationNullThresholdRow[];
  cases?: Array<Record<string, unknown>>;
  errors?: string[];
  runtime_s?: number;
};

export type ValidationNullPeriodSearch = {
  method?: string;
  thresholds?: number[];
  survey_grid?: ValidationNullGrid | null;
  global_multi_year_grid?: ValidationNullGrid | null;
  runtime_s?: number;
};

export type ValidationBinaryDiagnosticRow = {
  description?: string;
  condition?: string;
  thresholds?: Record<string, number>;
  n: number;
  current_recovered: number;
  current_rate: number | null;
  current_missed: number;
  diagnostic_flagged: number;
  diagnostic_rate: number | null;
  extra_over_current: number;
  caught_of_current_misses: number;
  by_depth: Array<{ depth_ppm: number; n: number; current_recovered: number; diagnostic_flagged: number }>;
  controls: {
    other_binary_subtypes: string[];
    other_binary_n: number;
    other_binary_flags: number;
    planet_n: number;
    planet_flags: number;
    total_n: number;
    total_flags: number;
  };
};

export type ValidationBinaryDiagnostics = {
  method?: string;
  rules_unchanged?: boolean;
  odd_even?: ValidationBinaryDiagnosticRow;
  v_shape?: ValidationBinaryDiagnosticRow;
};

export type ValidationBlockSummary = {
  method?: string;
  summary: ValidationInjectionSummary;
  runtime_s?: number;
  pixel_check?: ValidationBlendPixelCheck | null;
};

export type ValidationStarSummary = {
  id: string;
  tic: number;
  label?: string | null;
  sectors?: number[];
  n_sectors?: number;
  baseline_years?: number;
  n_points?: number;
  flat_scatter_ppm?: number;
  radius_rsun?: number | null;
};

export type ValidationMultiYearCompact = {
  method?: string;
  stars?: ValidationStarSummary[];
  planet?: ValidationBlockSummary | null;
  binary?: ValidationBlockSummary | null;
  blend?: ValidationBlockSummary | null;
  blind_discovery?: ValidationBlindDiscovery | null;
  global_blind?: ValidationGlobalBlind | null;
  null_period_search?: ValidationNullPeriodSearch | null;
  binary_diagnostics?: ValidationBinaryDiagnostics | null;
  runtime_s?: number;
};

export type ValidationMultiYearCase = {
  star_id: string;
  tic: number;
  injection: "planet" | "binary" | "blend" | string;
  binary_subtype?: string | null;
  injected_depth_ppm: number;
  injected_period_days: number;
  period_bin: string;
  injected_t0: number;
  injected_duration_hours: number;
  n_transits: number;
  n_transits_full?: number;
  n_transits_covered?: number;
  baseline_years: number;
  n_sectors: number;
  label: string;
  confidence?: string | null;
  hard_flags: string[];
  warning_codes: string[];
  recovered: boolean;
  detected: boolean;
  rejected: boolean;
  event_depth_snr: number | null;
  measured_depth_ppm: number | null;
  n_detections: number;
  odd_even_sigma: number | null;
  odd_even_fraction: number | null;
  depth_chi2_red: number | null;
  depth_rms_fraction: number | null;
  secondary_snr_half: number | null;
  secondary_snr_best: number | null;
  secondary_phase: number | null;
  secondary_depth_ratio: number | null;
  ingress_frac: number | null;
  shape_depth_ppm: number | null;
  centroid_significance: number | null;
  centroid_offset_px: number | null;
  injected_centroid_shift_px?: number | null;
  neighbor_offset_px?: number | null;
  binary_secondary_ratio?: number | null;
  binary_odd_even_scale?: number | null;
  v_shape_flat_fraction?: number | null;
};

export type ValidationMultiYearEphemeris = {
  star_id: string;
  tic: number;
  period_bin: string;
  period_days: number;
  duration_hours: number;
  n_transits_full: number;
  n_transits_covered: number;
};

export type ValidationMultiYearBlock = ValidationBlockSummary & { cases: ValidationMultiYearCase[] };

export type ValidationMultiYearPayload = {
  method: string;
  stars: ValidationStarSummary[];
  ephemerides: ValidationMultiYearEphemeris[];
  planet: ValidationMultiYearBlock;
  binary: ValidationMultiYearBlock;
  blend: ValidationMultiYearBlock;
  blind_discovery?: ValidationBlindDiscovery | null;
  global_blind?: ValidationGlobalBlind | null;
  null_period_search?: ValidationNullPeriodSearch | null;
  binary_diagnostics?: ValidationBinaryDiagnostics | null;
  runtime_s?: number;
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

export type PixelFlag = {
  code: string;
  severity?: string;
  sector?: number | null;
  detail: string;
};

export type PixelTransit = {
  epoch: number;
  tc: number;
  n_in: number;
  n_out: number;
  in_transit_coverage: number | null;
  amplitude_ppm: number | null;
  aperture_depth_ppm?: number | null;
  formal_sigma_a_ppm?: number | null;
  n_in_expected?: number | null;
  n_in_used?: number | null;
  n_in_missing?: number | null;
  n_in_manual_exclude?: number | null;
  n_in_other_quality?: number | null;
  n_in_no_pointing?: number | null;
  n_in_invalid_flux?: number | null;
};

export type PixelSector = {
  sector: number;
  status: string;
  n_transits?: number;
  n_predicted_transits?: number;
  n_controls?: number;
  calibration?: string | null;
  amplitude_ppm?: number | null;
  amplitude_err_ppm?: number | null;
  formal_amplitude_err_ppm?: number | null;
  amplitude_snr?: number | null;
  dx_px?: number | null;
  dx_err_px?: number | null;
  dy_px?: number | null;
  dy_err_px?: number | null;
  offset_px?: number | null;
  offset_arcsec?: number | null;
  min_in_transit_coverage?: number | null;
  n_partial_transits?: number | null;
  partial_coverage?: boolean | null;
  n_excluded_transits?: number;
  in_transit_expected?: number | null;
  in_transit_used?: number | null;
  in_transit_coverage?: number | null;
  in_transit_missing?: number | null;
  in_transit_manual_exclude?: number | null;
  in_transit_other_quality?: number | null;
  in_transit_no_pointing?: number | null;
  in_transit_invalid_flux?: number | null;
  tpf_file?: string | null;
  tpf_source?: string | null;
  note?: string | null;
  error?: string | null;
  transits?: PixelTransit[];
};

export type PixelInTransit = {
  expected: number;
  used: number;
  coverage: number | null;
  missing_data_gap: number;
  manual_exclude: number;
  other_quality: number;
  no_pointing: number;
  invalid_flux: number;
};

export type PixelCandidate = {
  id: string;
  tic: number;
  label?: string | null;
  confidence?: string | null;
  verdict: string;
  amplitude_ppm: number | null;
  amplitude_err_ppm: number | null;
  amplitude_snr: number | null;
  dx_px: number | null;
  dx_err_px: number | null;
  dy_px: number | null;
  dy_err_px: number | null;
  offset_px: number | null;
  offset_err_px: number | null;
  offset_arcsec: number | null;
  offset_err_arcsec: number | null;
  offset_snr: number | null;
  pixel_scale_arcsec?: number | null;
  n_sectors: number;
  n_sectors_used: number;
  n_sectors_not_covered?: number;
  n_sectors_no_data?: number;
  n_sectors_error?: number;
  excluded_sectors?: number[];
  n_transits: number;
  quality_policy?: string | null;
  in_transit?: PixelInTransit | null;
  flags: PixelFlag[];
  sectors: PixelSector[];
};

export type PixelCheckPayload = {
  generated_at: string;
  survey_name?: string | null;
  method?: string;
  nominal_pixel_scale_arcsec?: number;
  quality_policy?: string;
  cache?: {
    tpf_dir: string;
    tpfs_from_cache: number;
    tpfs_downloaded: number;
    tpfs_unavailable?: number;
    tpfs_cached_total: number;
  };
  counts: {
    checked: number;
    on_target: number;
    off_target: number;
    inconclusive: number;
    no_data: number;
  };
  candidates: PixelCandidate[];
};

export type SingleEventPixelCandidate = PixelCandidate & {
  star_label?: string | null;
  sector: number;
  tc_btjd: number;
  t14_days: number | null;
  duration_hours: number | null;
  sectors_used: number[];
  single_event: boolean;
  status: string;
  error?: string | null;
  sector_errors?: Array<{ sector: number | null; error: string | null }>;
};

export type SingleEventPixelPayload = Omit<PixelCheckPayload, "candidates"> & {
  candidates: SingleEventPixelCandidate[];
};

export type MultiSectorMatch = {
  sector: number;
  tc_btjd: number;
  depth_ppm: number;
  duration_hours: number;
  snr: number;
  classification: string;
  flags?: string[];
};

export type SectorCoverageRow = {
  sector: number;
  present: boolean;
  missing: boolean;
  short: boolean;
  short_reason?: string | null;
  n_cadences: number;
  span_days: number;
  start_btjd: number | null;
  end_btjd: number | null;
  max_gap_days: number | null;
  span_fraction: number;
  cadence_fraction: number;
};

export type MultiSectorSingle = {
  coverage_map?: SectorCoverageRow[];
  short_sectors?: number[];
  n_short_sectors?: number;
  sectors_searched: number[];
  missing_sectors?: number[];
  n_missing_sectors?: number;
  n_sectors_searched: number;
  n_other_sectors: number;
  other_sector_matches: MultiSectorMatch[];
  existing_signal_matches?: MultiSectorMatch[];
  n_existing_signal_matches?: number;
  n_existing_signal_sectors?: number;
  existing_signal_sectors?: number[];
  rejected_matches?: MultiSectorMatch[];
  n_rejected_matches?: number;
  rejected_sectors?: number[];
  n_matching_other_sectors: number;
  matching_sectors: number[];
  same_time_covered_sectors: number[];
  multi_sector_support: string;
  false_alarm_effect: string;
};

export type MultiSectorPair = {
  coverage_map?: SectorCoverageRow[];
  short_sectors?: number[];
  n_short_sectors?: number;
  sectors_searched: number[];
  missing_sectors?: number[];
  n_missing_sectors?: number;
  n_sectors_searched: number;
  defining_sectors: number[];
  extra_detected_sectors: number[];
  consistent_sectors: number[];
  n_consistent_sectors: number;
  n_covered_extra: number;
  n_detected_extra: number;
  n_missed_extra: number;
  false_alarm_effect: string;
};

export type CandidateRankingEntry = {
  rank: number;
  kind: string;
  id: string;
  sector: number | null;
  period_days: number | null;
  dt_days?: number | null;
  classification: string;
  planet_like: boolean;
  score: number;
  score_low: number;
  score_high: number;
  evidence_fingerprint?: string;
  survives_reason: string;
  main_risk: string;
  rank_factors: string[];
};

export type LongSearchEvent = {
  id: string;
  tic: number;
  star_label: string;
  sector: number;
  tc_btjd: number;
  t14_days: number;
  duration_hours: number;
  depth_ppm: number;
  depth_err_ppm: number;
  snr: number;
  snr_mf: number | null;
  resid_depth_ppm: number | null;
  resid_depth_err_ppm: number | null;
  resid_snr: number | null;
  resid_ratio: number | null;
  implied_radius_rjup: number | null;
  implied_radius_rearth: number | null;
  coverage: number;
  n_in: number;
  n_out: number;
  flat_frac: number;
  ingress_frac: number;
  rchi2: number;
  half_ratio: number;
  n_coincident: number;
  centroid: {
    dx: number;
    dx_err: number;
    dy: number;
    dy_err: number;
    significance: number;
    offset_px: number;
    offset_arcsec: number;
  } | null;
  ephemeris_match: {
    kind: string;
    source: string;
    period_days: number;
    t0: number;
    duration_hours: number;
    phase_days: number;
    phase_fraction: number;
    tolerance_days: number;
  } | null;
  flags: string[];
  classification: string;
  planet_like: boolean;
  multi_sector?: MultiSectorSingle | null;
  rank?: number;
  explain_away_score?: number;
  explain_away_score_low?: number;
  explain_away_score_high?: number;
  evidence_fingerprint?: string;
  survives_reason?: string;
  main_risk?: string;
  rank_factors?: string[];
};

export type LongPeriodPair = {
  id: string;
  tic: number;
  star_label: string;
  classification: string;
  planet_like: boolean;
  flags: string[];
  period_days: number;
  alias_n: number;
  status: string;
  n_covered_extra: number;
  n_detected_extra: number;
  n_missed_extra: number;
  depth_ppm: number;
  depth_err_ppm: number;
  duration_hours: number;
  dt_days: number;
  n_other_clean_events: number;
  defining_events: Array<{
    sector: number;
    tc_btjd: number;
    duration_hours: number;
    depth_ppm: number;
    snr: number;
    ephemeris_matched: boolean;
  }>;
  extra_epochs: Array<{
    tc_btjd: number;
    sector: number;
    depth_ppm: number;
    depth_err_ppm: number;
    snr: number;
    coverage: number;
    consistent: boolean;
  }>;
  alias_periods?: number[];
  n_alias_periods?: number;
  multi_sector?: MultiSectorPair | null;
  rank?: number;
  explain_away_score?: number;
  explain_away_score_low?: number;
  explain_away_score_high?: number;
  evidence_fingerprint?: string;
  survives_reason?: string;
  main_risk?: string;
  rank_factors?: string[];
};

/** Added for the data-integrity pass; older fixtures may lack it. */
export type SensitivityPass = {
  method: string;
  grid: {
    n_sectors: number;
    sectors: Array<{ sector: number; tic: number }>;
    positions_fraction: number[];
    durations_hours: number[];
    depths_ppm: number[];
  };
  baseline: Array<{
    depth_ppm: number;
    n: number;
    n_recovered: number;
    n_background: number;
    n_background_sites: number;
    rate: number | null;
    n_clean: number;
    clean_rate: number | null;
  }>;
  variants: Array<{
    name: string;
    config: Record<string, unknown>;
    summary: Array<{
      depth_ppm: number;
      n: number;
      n_recovered: number;
      n_background: number;
      n_background_sites: number;
      rate: number | null;
      n_clean: number;
      clean_rate: number | null;
    }>;
    decision: string;
    reason: string;
  }>;
  selected: string;
  selected_config: Record<string, unknown>;
  error: string | null;
  note: string;
};

export type LongSearchValidation = {
  injection_recovery: {
    method: string;
    n_sectors: number;
    sectors: Array<{ sector: number; tic: number }>;
    positions_fraction: number[];
    durations_hours: number[];
    depths_ppm: number[];
    cells: Array<{
      duration_hours: number;
      depth_ppm: number;
      n: number;
      n_peak: number;
      n_recovered: number;
      n_background: number;
      n_background_sites: number;
      n_clean: number;
      recovery_rate: number;
      clean_rate: number;
      median_depth_fraction: number | null;
      n_depth_fraction: number;
    }>;
    summary: Array<{
      depth_ppm: number;
      n: number;
      n_recovered: number;
      n_background: number;
      n_background_sites: number;
      rate: number | null;
      n_clean: number;
      clean_rate: number | null;
    }>;
    attenuation_check: {
      duration_hours: number;
      depths_ppm: number[];
      windows_days: number[];
      rows: Array<{
        window_days: number;
        n: number;
        n_peak: number;
        median_depth_fraction: number | null;
        mean_depth_fraction: number | null;
        p25_depth_fraction: number | null;
      }>;
      method: string;
    };
    runtime_s: number;
  };
  sensitivity_pass?: SensitivityPass | null;
  existing_ephemeris: {
    n_events_snr_ge_7: number;
    n_events_matched: number;
    n_stars_matched: number;
    by_source: Record<string, number>;
    note: string;
  };
  systematics_control: {
    n_refined_events: number;
    n_pool_events_snr_ge_5: number;
    n_common_mode_flagged_snr_ge_7: number;
    n_trend_vetoed_snr_ge_7: number;
    n_off_target_blends_snr_ge_7: number;
    note: string;
  };
  data_integrity: {
    strong_injection_probe: {
      passed: boolean;
      sector?: number;
      tic?: number;
      duration_hours?: number;
      depth_ppm?: number;
      n_probes: number;
      n_found: number;
      details: Array<{
        tc_btjd: number;
        found: boolean;
        n_peaks: number;
        classification?: string | null;
        resid_ok?: boolean | null;
        flags?: string[];
      }>;
      note: string;
    };
    background_gate_probe: {
      passed: boolean;
      sector?: number;
      tic?: number;
      tc_btjd?: number;
      depth_ppm?: number;
      duration_hours?: number;
      clean_baseline_flagged: boolean;
      injected_baseline_flagged: boolean;
      note: string;
    };
    passed: boolean;
    passed_scope?: string;
    reload_check: string;
    not_tested: string[];
  };
};

export type LongSearchPayload = {
  generated_at: string;
  survey_name: string;
  method: string;
  score_uncertainty_method?: string;
  settings: Record<string, number | number[]>;
  scope: {
    n_stars: number;
    n_stars_with_sectors: number;
    n_flagged_stars?: number;
    n_unflagged_stars?: number;
    n_sectors_searched: number;
    sectors: number[];
    n_cadences: number;
    search_runtime_s: number;
  };
  counts: {
    n_stars: number;
    n_flagged_stars?: number;
    n_unflagged_stars?: number;
    n_sectors_searched: number;
    n_raw_peaks: number;
    n_kept_peaks: number;
    n_refined_events: number;
    n_pool_events_snr_ge_5: number;
    n_events_snr_ge_7: number;
    n_stars_with_events: number;
    n_events_matched_existing_ephemeris: number;
    n_events_common_mode: number;
    n_events_trend_suspect: number;
    n_events_blend_or_off_target: number;
    n_events_known_star_dip: number;
    n_events_eclipsing_or_variable_dip: number;
    n_single_transit_candidates: number;
    n_planet_like_candidates: number;
    n_long_period_candidates: number;
    n_new_long_period_candidates: number;
    n_supported_long_period_candidates: number;
    n_pair_only_long_period_candidates: number;
    n_ranked_candidates: number;
    events_by_classification: Record<string, number>;
    long_period_by_classification: Record<string, number>;
  };
  candidate_ranking: CandidateRankingEntry[];
  single_transit_candidates: LongSearchEvent[];
  long_period_candidates: LongPeriodPair[];
  new_long_period_candidates: LongPeriodPair[];
  events: LongSearchEvent[];
  validation: LongSearchValidation | null;
};

export type AliasSearchOffPhaseDip = {
  phase: number;
  depth_ppm: number;
  depth_snr: number;
  n_transits: number;
  depth_ratio?: number;
};

export type AliasSearchCandidate = {
  input_period_days: number | null;
  source: string;
  relation: string;
  period_days: number | null;
  t0: number | null;
  duration_hours: number | null;
  mean_depth_ppm: number | null;
  depth_err_ppm: number | null;
  n_transits: number;
  n_detections: number;
  detection_fraction: number;
  depth_snr: number | null;
  depth_chi2_red: number | null;
  depth_rms_fraction: number | null;
  odd_even_sigma: number | null;
  odd_even_fraction: number | null;
  sector_diff: { sigma: number; fraction: number } | null;
  refined_depth_snr: number | null;
  checks: Record<string, boolean>;
  original_ephemeris: boolean;
  off_phase_dip: AliasSearchOffPhaseDip | null;
  secondary_eclipse: AliasSearchOffPhaseDip | null;
  original_capture: { n_detected: number; n_captured: number; fraction: number; tolerance_days: number } | null;
  reasons: string[];
  passed: boolean;
};

export type AliasSearchVariability = {
  period_days: number;
  raw_sigma_ppm: number;
  median_sector_rms_before_ppm: number | null;
  median_sector_rms_after_ppm: number | null;
  variation_explained: number;
  phase_scatter_deg: number | null;
  amplitude_ppm: number;
  global_amplitude_ppm: number | null;
  sector_amplitudes_ppm: number[];
  sector_phases_deg: number[];
  n_sectors_with_amplitude: number;
  n_sectors: number;
  ls_peak_period_days: number;
  ls_peak_power: number;
  ls_frequency_step: number;
  ls_n_frequencies: number;
  ls_peaks: Array<{ period_days: number; frequency_per_day: number; power: number }>;
  power_at_period: number;
  p0_ratio: number | null;
  relation_to_signal: string;
  needed_sectors_with_amplitude: number;
  checks: Record<string, boolean>;
  fail_reasons: string[];
  passed: boolean;
};

export type AliasSearchResolution = {
  type: "stellar_variability" | "consistent_ephemeris";
  period_days: number;
  note: string;
  relation_to_signal: string;
  p0_ratio: number | null;
  ls_power?: number;
  amplitude_ppm?: number;
  global_amplitude_ppm?: number | null;
  variation_explained?: number;
  phase_scatter_deg?: number | null;
  n_sectors_with_amplitude?: number;
  n_sectors?: number;
  t0?: number;
  duration_hours?: number;
  depth_ppm?: number | null;
  depth_err_ppm?: number | null;
  depth_snr?: number | null;
  n_transits?: number;
  n_detections?: number;
  detection_fraction?: number;
  depth_chi2_red?: number | null;
  depth_rms_fraction?: number | null;
  odd_even_sigma?: number | null;
  odd_even_fraction?: number | null;
  sector_diff?: { sigma: number; fraction: number } | null;
  input_period_days?: number;
  source?: string;
  relation?: string;
  secondary_eclipse?: AliasSearchOffPhaseDip | null;
  original_capture?: { n_detected: number; n_captured: number; fraction: number; tolerance_days: number } | null;
  flags?: string[];
};

export type AliasSearchStar = {
  id: string;
  tic: number;
  outcome: "resolved_period" | "resolved_variability" | "unresolved";
  label_unchanged: string;
  baseline_days: number;
  n_sectors: number;
  sectors: number[];
  n_points: number;
  signal: {
    period_days: number;
    t0: number;
    duration_hours: number;
    depth_ppm: number | null;
    depth_err_ppm: number | null;
    snr: number | null;
    n_transits: number | null;
    depth_chi2_red: number | null;
    odd_even_sigma: number | null;
    odd_even_fraction: number | null;
    flags: string[];
    hard_flags: string[];
  };
  variability: AliasSearchVariability;
  period_search: {
    n_bases: number;
    n_candidates: number;
    n_original_ephemeris: number;
    n_passed: number;
    rejection_counts: Record<string, number>;
    resolved_ephemerides: AliasSearchCandidate[];
    best_failed: AliasSearchCandidate | null;
  };
  resolution: AliasSearchResolution | null;
  unresolved_reasons: string[];
};

export type AliasSearchPayload = {
  generated_at: string;
  survey_name: string;
  method: string;
  settings: Record<string, number | string | number[] | string[]>;
  scope: {
    target_label: string;
    n_stars: number;
    n_sectors_searched: number;
    sectors: number[];
    n_cadences: number;
    baseline_min_days: number | null;
    baseline_max_days: number | null;
    baseline_max_years: number | null;
    search_runtime_s: number;
    workers: number;
  };
  counts: {
    n_stars: number;
    n_sectors_searched: number;
    n_cadences: number;
    n_candidates_tested: number;
    n_original_ephemeris_candidates: number;
    n_stars_with_consistent_period: number;
    n_resolved_period: number;
    n_resolved_variability: number;
    n_unresolved: number;
    n_resolved_total: number;
    resolved_period_ids: string[];
    resolved_variability_ids: string[];
    unresolved_ids: string[];
    outcome_counts: Record<string, number>;
    resolution_by_type: Record<string, number>;
    variability_relation_counts: Record<string, number>;
    candidate_rejection_counts: Record<string, number>;
  };
  stars: AliasSearchStar[];
  notes: string[];
};

export type DossierSite = {
  id: string;
  name: string;
  short_name: string;
  country: string;
  latitude_deg: number;
  longitude_deg: number;
  elevation_m: number;
};

export type DossierTransitSite = {
  site_id: string;
  name: string;
  altitude_deg: number;
  airmass: number;
  sun_altitude_deg: number;
};

export type DossierTransit = {
  epoch: number;
  mid_utc: string;
  start_utc: string;
  end_utc: string;
  duration_hours: number;
  n_sites: number;
  best_site_id: string;
  best_site: string;
  best_altitude_deg: number;
  sites: DossierTransitSite[];
};

export type DossierNextTransit = {
  epoch: number;
  mid_utc: string;
  observable: boolean;
  n_sites: number;
  best_site_id: string | null;
  best_site: string | null;
  best_altitude_deg: number | null;
};

export type DossierSiteVisibility = {
  id: string;
  name: string;
  short_name: string;
  country: string;
  n_observable: number;
  next_observable_utc: string | null;
  max_altitude_deg: number | null;
};

export type DossierTransits = {
  n_predicted_in_window: number;
  n_observable_in_window: number;
  next_transit: DossierNextTransit | null;
  next_observable: DossierTransit[];
  sites: DossierSiteVisibility[];
  best_site: { id: string; name: string; short_name: string } | null;
  n_sites_observable: number;
};

export type DossierRv = {
  stellar_mass_msun: number | null;
  assumptions: string;
  k_ms_1_mearth: number | null;
  k_ms_10_mearth: number | null;
  k_ms_1_mjup: number | null;
  benchmark_mass_mearth: number;
  benchmark_k_ms: number | null;
  benchmark_precision_ms: number;
  detection_sigma: number;
  n_epochs_5sigma: number | null;
  recommended_epochs: number | null;
  needed: string;
};

export type DossierImagingNeighbor = {
  source_id: string | null;
  separation_arcsec: number;
  g_mag: number | null;
  delta_g: number | null;
  inside_tess_pixel: boolean;
};

export type DossierImagingVsx = {
  name: string | null;
  type: string | null;
  period_days: number | null;
  separation_arcsec: number | null;
  inside_tess_pixel: boolean;
};

export type DossierImagingAsassn = {
  name: string | null;
  type: string | null;
  separation_arcsec: number | null;
  inside_tess_pixel: boolean;
  period_days?: number | null;
};

export type DossierImaging = {
  ruwe: number | null;
  high_ruwe: boolean;
  crowding_ratio_21: number | null;
  close_neighbor_risk: boolean;
  n_neighbors_within_pixel: number;
  neighbors: DossierImagingNeighbor[];
  vsx_neighbors: DossierImagingVsx[];
  asassn_neighbors: DossierImagingAsassn[];
  pixel_verdict: string | null;
  benchmark_contrast_mag: number;
  benchmark_separation_range_arcsec: number[];
  tess_pixel_arcsec: number;
  findings: string[];
  needed: string;
};

export type DossierSignalQuality = {
  flags: Flag[];
  flag_codes: string[];
  pixel_verdict: string | null;
  pixel_amplitude_ppm: number | null;
  pixel_amplitude_err_ppm: number | null;
  pixel_flags: string[];
  centroid_significance: number | null;
  centroid_offset_px: number | null;
  secondary_snr_half: number | null;
  odd_even_sigma: number | null;
  ruwe: number | null;
};

export type Dossier = {
  id: string;
  tic: number;
  label: string;
  confidence: string;
  not_confirmed: boolean;
  ra_deg: number;
  dec_deg: number;
  tmag: number | null;
  teff_k: number | null;
  logg: number | null;
  radius_rsun: number | null;
  stellar_mass_msun: number | null;
  gaia_source_id: string | null;
  parallax_mas: number | null;
  distance_pc: number | null;
  radius_rearth: number | null;
  radius_rjup: number | null;
  ephemeris: {
    period_days: number;
    t0_btjd: number;
    duration_hours: number;
    depth_ppm: number;
    depth_err_ppm: number | null;
    snr: number | null;
    n_transits_observed: number | null;
    baseline_days: number | null;
    sectors: number[];
  };
  signal_quality: DossierSignalQuality;
  transits: DossierTransits;
  rv: DossierRv;
  imaging: DossierImaging;
};

export type DossierPayload = {
  generated_at: string;
  survey_name: string;
  method: string;
  planning: {
    start_utc: string;
    end_utc: string;
    window_days: number;
    min_target_altitude_deg: number;
    max_sun_altitude_deg: number;
    max_transits_listed: number;
    criteria: string;
    runtime_s: number;
  };
  settings: Record<string, number | string | number[] | string[]>;
  sites: DossierSite[];
  counts: {
    n_candidates: number;
    n_transits_predicted_in_window: number;
    n_transits_observable_in_window: number;
    n_candidates_with_observable_transit: number;
    n_candidates_with_high_ruwe: number;
    n_candidates_with_neighbor_within_pixel: number;
    n_candidates_with_pixel_warning: number;
  };
  dossiers: Dossier[];
  notes: string[];
};

export type EventViewerPixelSummary = {
  verdict: string;
  amplitude_ppm: number | null;
  amplitude_err_ppm: number | null;
  amplitude_snr: number | null;
  offset_px: number | null;
  offset_err_px: number | null;
  offset_arcsec: number | null;
  offset_snr: number | null;
  pixel_scale_arcsec: number | null;
  n_controls: number | null;
  formal_amplitude_err_ppm: number | null;
  in_transit_used: number | null;
  in_transit_expected: number | null;
  tpf_file: string | null;
  tpf_source: string | null;
};

export type EventViewerFollowUpStep = {
  priority: string;
  reason: string;
  actions: string[];
};

export type EventViewerEvent = {
  id: string;
  tic: number;
  star_label: string | null;
  sector: number;
  tc_btjd: number;
  t14_days: number;
  duration_hours: number;
  depth_ppm: number | null;
  depth_err_ppm: number | null;
  snr: number | null;
  resid_snr: number | null;
  implied_radius_rjup: number | null;
  planet_like: boolean;
  classification: string;
  flags: string[];
  rank: number | null;
  score: number | null;
  score_low: number | null;
  score_high: number | null;
  survives_reason: string | null;
  main_risk: string | null;
  rank_factors: string[];
  multi_sector: MultiSectorSingle | null;
  window_half_days: number;
  light_curve: {
    t_btjd: number[];
    detrended_ppm: number[];
    residual_ppm: number[];
    binned_detrended: { t: number[]; ppm: number[]; err_ppm: number[] };
    binned_residual: { t: number[]; ppm: number[]; err_ppm: number[] };
  };
  pixel_check: EventViewerPixelSummary | null;
  planet_confirmation?: boolean;
  confirmation_status?: string;
  follow_up_plan: {
    planet_confirmation?: boolean;
    confirmation_status?: string;
    confirmation_note?: string;
    priority_order: string[];
    order_note: string;
    pixel_centroid: EventViewerFollowUpStep;
    radial_velocity: EventViewerFollowUpStep;
    other: string[];
  };
};

export type SecondLookVariant = {
  name: string;
  config: Record<string, unknown>;
  summary: Array<{
    depth_ppm: number;
    n: number;
    n_recovered: number;
    n_background: number;
    n_background_sites: number;
    n_clean: number;
  }>;
  decision: string;
  reason: string;
  gain: number;
};

export type SecondLookNoiseTierRow = {
  tier: string;
  depth_ppm: number;
  n: number;
  n_recovered: number;
  n_background: number;
  n_background_sites: number;
  n_clean: number;
  rate: number;
};

export type SecondLookDurationRow = {
  duration_hours: number;
  n: number;
  n_recovered: number;
  n_background: number;
  n_background_sites: number;
  rate: number | null;
};

export type SecondLookNoisyStress = {
  summary: Array<{
    depth_ppm: number;
    n: number;
    n_recovered: number;
    n_background: number;
    n_background_sites: number;
    rate: number | null;
    n_clean?: number;
    clean_rate?: number | null;
  }>;
  n_sectors?: number;
  sectors?: Array<{ sector: number; tic: number }>;
  method?: string;
  positions_fraction?: number[];
  durations_hours?: number[];
  depths_ppm?: number[];
  n_injections?: number;
  runtime_s?: number | null;
};

export type SecondLookNoisyStressBlock = {
  summary?: SecondLookNoisyStress["summary"];
  n_sectors?: number;
  sector_keys?: string[];
  sectors?: Array<Record<string, unknown>>;
  method?: string;
  positions_fraction?: number[];
  durations_hours?: number[];
  depths_ppm?: number[];
  n_injections?: number;
  n_injections_per_config?: number;
  runtime_s?: number | null;
};

export type SecondLookExtendedResult = {
  summary: Array<{
    depth_ppm: number;
    n: number;
    n_recovered: number;
    n_background: number;
    n_background_sites: number;
    rate: number | null;
    n_clean: number;
    clean_rate: number | null;
  }>;
  n_sectors: number;
  method: string;
  by_noise_tier: SecondLookNoiseTierRow[];
  by_duration: SecondLookDurationRow[];
  search_config: Record<string, unknown>;
  noisy_stress?: SecondLookNoisyStress | null;
  runtime_s?: number | null;
};

export type SecondLookExtendedVariant = {
  name: string;
  selected: boolean;
  pinned_decision?: string | null;
  pinned_reason?: string | null;
  pinned_gain?: number | null;
  config?: Record<string, unknown>;
  decision: string;
  reason: string;
  extended_gain: number;
  passed_extended: boolean;
  summary: SecondLookExtendedResult["summary"];
  by_noise_tier: SecondLookNoiseTierRow[];
  by_duration: SecondLookDurationRow[];
  noisy_stress?: SecondLookNoisyStress | null;
};

export type SecondLookSectorDraw = {
  seed: number;
  algorithm: string;
  requested_random_sectors: number;
  population_size: number;
  population_sha256: string;
  population?: Array<{ key: string; sector: number; tic: number; noise_ppm: number }>;
  exclude_keys: string[];
  drawn_keys: string[];
  drawn?: Array<{ key: string; sector: number; tic: number; noise_ppm: number }>;
};

export type SecondLookExtendedValidation = {
  method: string;
  grid: {
    n_sectors: number;
    n_pinned_sectors?: number;
    n_random_sectors?: number;
    n_variants_tested?: number;
    variant_names?: string[];
    sectors: Array<{
      sector: number; tic: number; noise_ppm: number | null; noise_tier: string; key: string;
      source?: string; pinned?: boolean;
    }>;
    positions_fraction: number[];
    durations_hours: number[];
    depths_ppm: number[];
    n_injections_per_config: number;
    noise_tiers: Record<string, string>;
    sector_draw?: SecondLookSectorDraw;
    noisy_stress?: SecondLookNoisyStressBlock;
  };
  selected: string | null;
  selected_config?: Record<string, unknown>;
  baseline_config?: Record<string, unknown>;
  baseline?: SecondLookExtendedResult;
  variant?: SecondLookExtendedResult;
  variants?: SecondLookExtendedVariant[];
  rejected_variants?: SecondLookExtendedVariant[];
  rejected_variants_passing_extended?: string[];
  rejected_variant_note?: string;
  comparison: { decision: string; reason: string; gain: number };
  accepted: boolean;
  error: string | null;
  runtime_s: number;
};

export type SecondLookCommonModeStar = {
  id: string;
  tic: number | null;
  sector: number;
  tc_btjd: number;
  offset_hours: number;
  depth_ppm: number;
  snr: number;
  event_origin: string;
  is_target: boolean;
};

export type SecondLookCommonModeMap = {
  key: string;
  id: string;
  kind: string;
  tic: number | null;
  sector: number;
  tc_btjd: number;
  depth_ppm: number;
  snr: number;
  n_coincident: number;
  n_stars_mapped: number;
  matches_n_coincident: boolean;
  window_days: number;
  min_stars: number;
  max_depth_fraction: number;
  pool: string;
  summary: string;
  stars: SecondLookCommonModeStar[];
};

export type SecondLookNewEventPixelCheck = {
  verdict: string;
  status?: string | null;
  note?: string;
  planet_confirmation?: boolean;
  amplitude_ppm?: number | null;
  amplitude_err_ppm?: number | null;
  amplitude_snr?: number | null;
  offset_px?: number | null;
  offset_err_px?: number | null;
  offset_snr?: number | null;
  pixel_scale_arcsec?: number | null;
  in_transit_used?: number | null;
  in_transit_expected?: number | null;
  error?: string | null;
};

export type RunHistoryRankingRow = {
  rank: number | null;
  id: string | null;
  kind: string | null;
  sector: number | null;
  period_days: number | null;
  score: number | null;
  score_low: number | null;
  score_high: number | null;
  evidence_fingerprint: string | null;
};

export type RunHistoryPayload = {
  schema_version?: number;
  generated_at: string;
  method?: string;
  runs: Array<{
    schema_version: number;
    recorded_at: string;
    ranking: RunHistoryRankingRow[];
    counts: Record<string, number>;
    payload_hashes: Record<string, { sha256: string; bytes: number; schema_version?: number }>;
    extended_sector_draw?: Record<string, unknown>;
  }>;
};

export type ReviewQueuePixelCheck = {
  verdict: string;
  status?: string | null;
  note?: string;
  planet_confirmation?: boolean;
  amplitude_ppm?: number | null;
  amplitude_err_ppm?: number | null;
  amplitude_snr?: number | null;
  offset_px?: number | null;
  offset_err_px?: number | null;
  offset_snr?: number | null;
  pixel_scale_arcsec?: number | null;
  in_transit_used?: number | null;
  in_transit_expected?: number | null;
  tpf_source?: string | null;
  tpf_file?: string | null;
  error?: string | null;
};

export type ManifestFile = {
  name: string;
  sha256: string;
  bytes: number;
};

export type ManifestPayload = {
  schema_version?: number;
  generated_at: string;
  payload?: string;
  scope?: string;
  hash_algorithm?: string;
  bundle_sha256: string;
  bundle_bytes: number;
  n_files: number;
  files: ManifestFile[];
};

export type ReviewQueueEntry = {
  key: string;
  id: string;
  tic: number | null;
  star_label: string | null;
  sector: number;
  tc_btjd: number;
  duration_hours: number;
  t14_days?: number | null;
  depth_ppm: number;
  depth_err_ppm?: number | null;
  snr: number;
  resid_snr?: number | null;
  resid_ok?: boolean | null;
  coverage?: number | null;
  centroid_hard?: boolean | null;
  common_mode?: boolean | null;
  n_coincident?: number | null;
  flags: string[];
  classification: string;
  diagnostic_only: boolean;
  promoted: false;
  planet_confirmation: false;
  confirmation_status: string;
  pixel_check: ReviewQueuePixelCheck;
  common_mode_map: SecondLookCommonModeMap | null;
  common_mode_map_key: string | null;
  common_mode_map_attached: boolean;
  common_mode_star_count: number;
  common_mode_matches_n_coincident: boolean | null;
  follow_up_status: string;
  guard: string;
};

export type TriageStatusValue = "unreviewed" | "follow_up" | "needs_data" | "not_a_candidate";

export type ReviewQueuePayload = {
  schema_version?: number;
  generated_at: string;
  source_payload?: string;
  source_generated_at?: string | null;
  source_secondlook_sha256?: string | null;
  planet_confirmation: false;
  not_confirmed_note: string;
  guard_text: string;
  method: string;
  counts: {
    n_entries: number;
    n_single_transit_candidates: number;
    n_single_transit_candidates_pixel_checked: number;
    n_pixel_checked: number;
    n_pixel_not_applicable: number;
    n_pixel_not_checked: number;
    n_entries_with_common_mode_map: number;
    n_common_mode_map_mismatches: number;
    n_maps_not_attached: number;
    n_entries_truncated_in_source: number;
    n_planet_confirmations: number;
  };
  entries: ReviewQueueEntry[];
  unmatched_maps: SecondLookCommonModeMap[];
};

export type SecondLookRepeatEvent = {
  sector: number;
  tc_btjd: number;
  duration_hours: number;
  depth_ppm: number;
  depth_err_ppm: number;
  snr: number;
  resid_snr: number | null;
  resid_ok: boolean;
  coverage: number;
  centroid_hard: boolean;
  common_mode: boolean;
  n_coincident: number;
  flags: string[];
  classification: string | null;
  snr_ok: boolean;
  is_primary_event: boolean;
  similar_to_primary: boolean;
  repeat_candidate: boolean;
};

export type SecondLookRepeatCheck = {
  id: string;
  tic?: number;
  error?: string;
  primary_event?: {
    sector: number;
    tc_btjd: number;
    duration_hours: number;
    depth_ppm: number;
    snr: number;
  };
  sectors_checked?: number[];
  sector_coverage?: SectorCoverageRow[];
  sector_reports?: Array<{ sector: number; present: boolean; n_peaks_scanned: number }>;
  n_peaks_scanned?: number;
  n_events_snr_ge_5?: number;
  n_repeat_candidates?: number;
  n_similar_sub_threshold?: number;
  repeat_candidates?: SecondLookRepeatEvent[];
  events?: SecondLookRepeatEvent[];
  interpretation?: string;
};

export type SecondLookPayload = {
  schema_version?: number;
  generated_at: string;
  survey_name: string;
  method: string;
  planet_confirmation: boolean;
  not_confirmed_note: string;
  thresholds_validation: {
    method: string;
    grid: {
      n_sectors: number;
      sectors: Array<{ sector: number; tic: number }>;
      positions_fraction: number[];
      durations_hours: number[];
      depths_ppm: number[];
    };
    baseline: Array<{
      depth_ppm: number;
      n: number;
      n_recovered: number;
      n_background: number;
      n_background_sites: number;
      n_clean: number;
    }>;
    variants: SecondLookVariant[];
    accepted: string[];
    selected: string | null;
    selected_config: Record<string, unknown> | null;
    diagnostic_config: Record<string, unknown>;
    diagnostic_variant: string | null;
    error: string | null;
  };
  repeat_checks: SecondLookRepeatCheck[];
  extended_validation: SecondLookExtendedValidation;
  common_mode_maps: SecondLookCommonModeMap[];
  unflagged_search: {
    config: Record<string, unknown>;
    status: string;
    validation_passed: boolean;
    promoted: boolean;
    diagnostic_only: boolean;
    promotion_rule: string;
    note: string;
    n_stars: number;
    n_sectors_searched: number;
    n_cadences: number;
    n_raw_peaks: number;
    n_kept_peaks: number;
    n_refined_events: number;
    n_events_at_detection: number;
    n_new_events_vs_canonical: number;
    n_new_single_transit_candidates: number;
    n_new_long_period_candidates: number;
    n_new_single_dips_pixel_checked?: number;
    extended_validation_passed?: boolean;
    new_events: Array<{
      id: string;
      tic: number;
      sector: number;
      tc_btjd: number;
      duration_hours: number;
      depth_ppm: number;
      snr: number;
      resid_snr: number | null;
      classification: string;
      flags: string[];
      diagnostic_only: boolean;
      promoted: boolean;
      planet_confirmation?: boolean;
      confirmation_status?: string;
      pixel_check?: SecondLookNewEventPixelCheck;
    }>;
    new_events_truncated: number;
    new_long_period_candidates: Array<Record<string, unknown>>;
    new_long_period_candidates_truncated: number;
    events_by_classification_at_detection: Record<string, number>;
    new_events_by_classification: Record<string, number>;
    long_period_by_classification: Record<string, number>;
    runtime_s: number;
  };
  counts: {
    n_repeat_targets_checked: number;
    n_repeat_candidates: number;
    n_repeat_similar_sub_threshold: number;
    n_unflagged_stars: number;
    n_unflagged_new_events: number;
    n_unflagged_new_single_dips: number;
    n_unflagged_new_long_period_pairs: number;
    n_lower_threshold_variants_accepted: number;
    n_new_single_dips_pixel_checked?: number;
    n_common_mode_maps?: number;
    n_common_mode_map_mismatches?: number;
    n_extended_validation_sectors?: number;
    n_extended_validation_accepted?: number;
    n_extended_validation_variants_tested?: number;
    n_extended_validation_rejected_passing?: number;
    n_extended_noisy_stress_sectors?: number;
  };
};

export type SingleEventViewerPayload = {
  generated_at: string;
  survey_name: string;
  method: string;
  not_confirmed_note: string;
  score_uncertainty_method?: string | null;
  counts: {
    n_ranked_single_transits: number;
    n_viewers: number;
    n_with_pixel_check: number;
  };
  events: EventViewerEvent[];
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
  multi_year_injection?: ValidationMultiYearPayload | null;
  notes: string[];
};
