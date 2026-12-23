export type VesselGeometry =
  | 'carotid_bulb_plaque'
  | 'eccentric_stenosis'
  | 'fusiform_aaa'
  | 'coronary_s_curve'
  | 'tandem_stent_restenosis'
  | 'saccular_berry_aneurysm'
  | 'aortic_arch_coarctation'
  | 'helical_swirl_artery'
  | 'post_stenotic_aneurysm'
  | 'tortuous_aaa_ectasia'
  | 'renal_ostial_plaque'
  | 'popliteal_entrapment_bend'
  | 'femoral_stent_overlap'
  | 'vertebrobasilar_dolichoectasia'
  | 'graft_anastomosis_hood'
  | 'carotid_web_shelf'
  | 'fmd_string_of_beads'
  | 'subclavian_artery_kink'
  | 'iliac_kissing_stents'
  | 'av_fistula_swing_segment'
  | 'mycotic_saccular_bleb';

export type RheologyModel = 'BirdCarreau' | 'Casson' | 'HerschelBulkley' | 'Newtonian';
export type WallFieldId = 'TAWSS_pa' | 'OSI' | 'RRT' | 'ECAP' | 'Peak_WSS_pa' | 'p_mmhg' | 'mu_mpas';
export type FluidFieldId = 'U_mag' | 'p_mmhg' | 'mu_mpas' | 'Shear_s';
export type PaletteId = 'arterial' | 'rainbow' | 'viridis';

export interface VascularWssParams {
  geometry: VesselGeometry;
  rheology: RheologyModel;
  diameter_mm: number;
  severity_pct: number;
  mean_flow_ml_min: number;
  heart_rate_bpm: number;
  pulsatility_index: number;
}

export interface VascularWssKpis {
  mean_tawss_pa: number;
  max_tawss_pa: number;
  peak_systolic_wss_pa: number;
  max_osi: number;
  mean_osi: number;
  max_rrt: number;
  max_ecap: number;
  low_tawss_area_pct: number;
  high_osi_area_pct: number;
  peak_velocity_ms: number;
  peak_dp_mmhg: number;
  mean_viscosity_mpas: number;
  reynolds_mean: number;
  womersley_alpha: number;
  n_cells: number;
  n_nodes: number;
  vessel_length_mm: number;
}

export interface VascularWssMetrics {
  case_key: string;
  solver: string;
  params: VascularWssParams;
  kpis: VascularWssKpis;
  charts: {
    axial_biomarkers: {
      s_over_d: number[];
      tawss_pa: number[];
      osi: number[];
      rrt: number[];
      p_mmhg: number[];
    };
    cardiac_cycle: {
      t_phase: number[];
      u_max_ms: number[];
      dp_mmhg: number[];
      wss_mean_pa: number[];
      wss_max_pa: number[];
    };
  };
  timing_sec: {
    mesh_morph: number;
    pimple_foam: number;
    vtk_biomarkers: number;
    total: number;
  };
  computed_at: string;
}

export interface VascularWssResponse {
  status: string;
  cached: boolean;
  backend: string;
  case_key: string;
  metrics: VascularWssMetrics;
  urls: {
    wall: string;
    slice_long: string;
    slice_cross: string;
    streamlines: string;
    metrics: string;
  };
}
