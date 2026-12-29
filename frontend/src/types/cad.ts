export interface BoundingBox {
  min_x: number;
  min_y: number;
  min_z: number;
  max_x: number;
  max_y: number;
  max_z: number;
  size_x: number;
  size_y: number;
  size_z: number;
  center: [number, number, number];
}

export interface GeometricElement {
  id: string;
  kind: "plane" | "hole";
  face_index: number;
  center: [number, number, number];
  normal: [number, number, number];
  area: number;
  bbox: BoundingBox;
  width?: number | null;
  height?: number | null;
  diameter?: number | null;
  radius?: number | null;
  depth?: number | null;
  is_internal?: boolean | null;
  label: string;
}

export interface StepInspectionResult {
  source_filename: string;
  coordinate_system: "CAD_Z_UP_MM";
  solid_count: number;
  total_face_count: number;
  bbox: BoundingBox;
  planes: GeometricElement[];
  holes: GeometricElement[];
  element_map: Record<string, GeometricElement>;
  glb_path?: string | null;
}

export interface SessionCreateResponse {
  session_id: string;
  source_filename: string;
  glb_url: string;
  inspection: StepInspectionResult;
  llm_configured: boolean;
  asr_enabled: boolean;
}

export interface EngineeringParams {
  part_name: string;
  part_type: "l_bracket" | "adapter_plate" | "flange_collar" | "custom";
  thickness_mm: number;
  flange_extension_mm: number;
  extend_direction: "-X" | "+X" | "-Y" | "+Y" | "-Z" | "+Z";
  clearance_mm: number;
  mount_hole_clearance_mm: number;
  base_slot_count: number;
  base_slot_diameter_mm: number;
  base_slot_length_mm: number;
  rib_thickness_mm: number;
  fillet_radius_mm: number;
  extra_notes: string;
  design_mode: "llm" | "parametric_template";
}

export interface PlanResponse {
  mode_used: "llm" | "parametric_template";
  params: EngineeringParams;
  reasoning: string;
  selected_elements: GeometricElement[];
  warnings: string[];
}

export interface InterferenceReport {
  has_interference: boolean;
  interference_volume_mm3: number;
  interference_bbox?: BoundingBox | null;
  tolerance_mm3: number;
  summary: string;
}

export interface AttemptLog {
  attempt: number;
  success: boolean;
  error?: string | null;
  duration_ms: number;
}

export interface VersionRecord {
  version_id: string;
  created_at: string;
  mode_used: "llm" | "parametric_template" | "custom_code";
  prompt: string;
  selected_element_ids: string[];
  params: EngineeringParams;
  code: string;
  part_glb_url: string;
  part_step_url: string;
  assembly_step_url?: string | null;
  part_bbox: BoundingBox;
  interference: InterferenceReport;
  attempts: AttemptLog[];
}

export interface HistoryResponse {
  active_version_id: string | null;
  versions: VersionRecord[];
}

export interface DrawingExportResponse {
  version_id: string;
  paper_size: "A4" | "A3";
  scale_label: string;
  svg_url: string;
  dxf_url: string;
  pdf_url: string;
  part_step_url: string;
  assembly_step_url: string;
  bundle_zip_url: string;
  svg_content: string;
  dimensions_summary: Record<string, unknown>;
}

export interface WsProgressEvent {
  type: "status" | "attempt" | "complete" | "error";
  stage?: string;
  message: string;
  attempt?: number;
  max_attempts?: number;
  timestamp?: string;
}
