/**
 * TypeScript contracts mirroring Phase 5-used live Phase 4 backend schemas.
 *
 * Uses `as const` arrays + string unions (no TypeScript `enum`) to stay
 * compliant with `erasableSyntaxOnly: true`.
 *
 * NOTE: Async job-polling DTOs are intentionally deferred (see Phase 5 plan §5.1).
 */

export interface HealthResponse {
  status: string
  service: string
  version: string
}

export const CAPABILITY_STATES = [
  'installed',
  'importable',
  'operational',
  'uninitialized',
  'unavailable',
  'failed',
] as const

export type CapabilityState = (typeof CAPABILITY_STATES)[number]

export interface CapabilityStatus {
  available: boolean
  mandatory: boolean
  state: CapabilityState
  reason: string | null
}

export interface DeviceStatus {
  cpu: CapabilityStatus
  cuda: CapabilityStatus
}

export interface ReadinessResponse {
  ready: boolean
  status: string
  storage_ok: boolean
  engines: Record<string, CapabilityStatus>
  devices: DeviceStatus
  ocr_available: boolean
  external_ai_enabled: boolean
  checks: Record<string, boolean>
}

export interface ReadinessCheckResult {
  httpStatus: 200 | 503
  data: ReadinessResponse
}

export interface SessionCreateRequest {
  ttl_seconds?: number | null
}

export interface SessionCreateResponse {
  session_id: string
  created_at: string
  expires_at: string
}

export interface SessionDeleteResponse {
  session_id: string
  deleted: boolean
  files_removed: number
}

export interface ImageUploadResponse {
  image_id: string
  width: number
  height: number
  format: string
  preview_url: string
}

export interface ImageDeleteResponse {
  image_id: string
  deleted: boolean
}

export interface ApiErrorDetail {
  code: string
  message: string
  correlation_id?: string
  request_id?: string
  details?: Record<string, unknown> | null
}

export interface ApiErrorEnvelope {
  error: ApiErrorDetail
}

/**
 * Active uploaded image tracked in client workspace state.
 * Retains client-observed `sizeBytes` because live `POST /images` omits `size_bytes`.
 */
export interface UploadedDocumentImage {
  imageId: string
  sessionId: string
  width: number
  height: number
  format: string
  previewUrl: string
  fileName: string
  sizeBytes: number
  uploadedAt: string
}

/* -------------------------------------------------------------------------
 * Phase 6 & Phase 7 Scanning, Enhancement, Corners & Export DTOs
 * (SRS v1.3 API-05/07/08/09/10/19/20)
 * ------------------------------------------------------------------------- */

export const IMAGE_VARIANTS = [
  'original',
  'warped',
  'warped_preview',
  'warped_preview_live',
  'enhanced',
  'enhanced_preview',
  'thumbnail',
] as const

export type ImageVariant = (typeof IMAGE_VARIANTS)[number]

export const ENHANCE_MODES = [
  'original',
  'colour',
  'grayscale',
  'otsu',
  'adaptive_threshold',
] as const

export type EnhanceMode = (typeof ENHANCE_MODES)[number]

export const ASPECT_MODES = ['auto', 'a4', 'letter'] as const

export type AspectMode = (typeof ASPECT_MODES)[number]

export const EXPORT_FORMATS = ['jpeg', 'png', 'pdf'] as const

export type ExportFormat = (typeof EXPORT_FORMATS)[number]

export const PDF_PAGE_SIZES = ['auto', 'a4', 'letter'] as const

export type PdfPageSize = (typeof PDF_PAGE_SIZES)[number]

export type CornerPoint = [number, number]

export interface DetectCandidateQuad {
  corners: CornerPoint[]
  confidence: number
  is_clipped: boolean
}

export interface DetectRequest {
  diagnostic?: boolean
  max_candidates?: number
}

export interface DetectResponse {
  corners: CornerPoint[]
  confidence: number
  auto_detected: boolean
  is_clipped: boolean
  needs_manual_review?: boolean
  pipeline_id: string
  pipeline_version: string
  is_provisional: boolean
  failure_reason: string | null
  candidates?: DetectCandidateQuad[] | null
  stage_path?: string[] | null
  timings_ms?: Record<string, number> | null
}

export interface ScanRequest {
  corners?: CornerPoint[] | null
  trim_margin_px?: number
  rotation_deg?: number
  auto_align?: boolean
  aspect_mode?: AspectMode
  preview_only?: boolean
}

export interface ScanResponse {
  scan_id: string
  width: number
  height: number
  preview_url: string
  ordered_corners: CornerPoint[]
  auto_detected: boolean
  applied_rotation_deg?: number
  deskew_angle_deg?: number
  aspect_mode?: AspectMode
  preview_only?: boolean
  timings_ms?: Record<string, number> | null
}

export interface CornersUpdateRequest {
  corners: CornerPoint[]
}

export interface CornersUpdateResponse {
  corners: CornerPoint[]
  is_valid: boolean
  preview_url: string
}

export interface EnhanceRequest {
  mode: EnhanceMode
  brightness?: number
  contrast?: number
  sharpen?: number
  clahe?: boolean
  clahe_clip_limit?: number
  shadow?: boolean
  denoise?: number
  adaptive_block_size?: number | null
  adaptive_c?: number
}

export interface EnhanceAppliedParams {
  mode: EnhanceMode
  brightness: number
  contrast: number
  sharpen: number
  clahe?: boolean
  clahe_clip_limit?: number
  shadow?: boolean
  denoise?: number
  adaptive_block_size?: number | null
  adaptive_c?: number
}

export interface EnhanceResponse {
  scan_id: string
  preview_url: string
  applied_params: EnhanceAppliedParams
  timings_ms?: Record<string, number> | null
}

export interface ExportRequest {
  image_id: string
  format: ExportFormat
  quality?: number
  pdf_page_size?: PdfPageSize
  filename?: string | null
}

export interface ExportResponse {
  export_id: string
  download_url: string
  filename: string
  format: ExportFormat
  size_bytes: number
}

/* -------------------------------------------------------------------------
 * Phase 8 Stage 4 Batch Upload, Batch Processing & Pages DTOs
 * (SRS v1.3 API-04b, API-05 thumbnail, API-15/16/17/15b, API-18)
 * ------------------------------------------------------------------------- */

export const PAGE_ROTATIONS = [0, 90, 180, 270] as const

export type PageRotation = (typeof PAGE_ROTATIONS)[number]

export const BATCH_ITEM_STATUSES = [
  'queued',
  'processing',
  'completed',
  'needs_review',
  'failed',
  'cancelled',
] as const

export type BatchItemStatus = (typeof BATCH_ITEM_STATUSES)[number]

export const BATCH_STATUSES = [
  'queued',
  'processing',
  'cancelling',
  'completed',
  'completed_with_errors',
  'failed',
  'cancelled',
] as const

export type BatchStatus = (typeof BATCH_STATUSES)[number]

export const TERMINAL_BATCH_STATUSES = [
  'completed',
  'completed_with_errors',
  'failed',
  'cancelled',
] as const

export type TerminalBatchStatus = (typeof TERMINAL_BATCH_STATUSES)[number]

export interface BatchUploadItemResult {
  index: number
  status: 'succeeded' | 'failed'
  image: ImageUploadResponse | null
  error: ApiErrorDetail | null
}

export interface BatchUploadResponse {
  total: number
  succeeded_count: number
  failed_count: number
  results: BatchUploadItemResult[]
}

export interface PageResponse {
  page_id: string
  image_id: string
  order_index: number
  rotation_deg: PageRotation
  width: number
  height: number
  warped_width: number | null
  warped_height: number | null
  has_warped: boolean
  has_enhanced: boolean
  auto_detected: boolean | null
  auto_detected_corners: CornerPoint[] | null
  manual_corners: CornerPoint[] | null
  detection_confidence: number | null
  is_clipped: boolean
  needs_manual_review: boolean
  is_provisional: boolean
  state_revision: number
  active_batch_id: string | null
  thumbnail_url: string
  created_at: string
  updated_at: string
}

export interface PagesListResponse {
  pages: PageResponse[]
  total_pages: number
  max_pages: number
}

export interface PagesUpdateResponse {
  pages: PageResponse[]
  total_pages: number
}

export type PagesUpdateRequest =
  | { action: 'add'; image_ids: string[]; insert_index?: number | null }
  | { action: 'remove'; page_ids: string[] }
  | { action: 'reorder'; page_order: string[] }
  | {
      action: 'replace'
      page_id: string
      image_id: string
      preserve_rotation?: boolean
    }
  | { action: 'rotate'; page_ids: string[]; delta_deg: number }

export interface BatchScanConfig {
  trim_margin_px?: number
  rotation_deg?: number
  auto_align?: boolean
  aspect_mode?: AspectMode
}

export interface BatchCreateRequest {
  image_ids: string[]
  scan_config?: BatchScanConfig
  enhance_config?: EnhanceRequest | null
  add_to_pages?: boolean
  preset_name?: string | null
}

export interface BatchCreateResponse {
  batch_id: string
  job_id: string
  status: BatchStatus
  total_items: number
  retried_from_batch_id: string | null
  created_at: string
}

export interface BatchRetryRequest {
  image_ids?: string[] | null
}

export interface BatchCancelResponse {
  batch_id: string
  status: 'cancelling' | 'cancelled'
}

export interface BatchProgress {
  total_items: number
  queued_count: number
  processing_count: number
  completed_count: number
  needs_review_count: number
  failed_count: number
  cancelled_count: number
  percent: number
  retry_eligible_count: number
}

export interface BatchItemResponse {
  image_id: string
  order_index: number
  status: BatchItemStatus
  auto_detected: boolean | null
  confidence: number | null
  is_clipped: boolean
  needs_manual_review: boolean
  is_provisional: boolean
  error_code: string | null
  error_message: string | null
  timings_ms: Record<string, number> | null
  started_at: string | null
  finished_at: string | null
}

export interface BatchStatusResponse {
  batch_id: string
  job_id: string
  status: BatchStatus
  is_provisional: boolean
  preset_name: string | null
  retried_from_batch_id: string | null
  add_to_pages: boolean
  progress: BatchProgress
  items: BatchItemResponse[]
  created_at: string
  updated_at: string
}

export interface BatchListResponse {
  batches: BatchStatusResponse[]
  total_batches: number
}

/* -------------------------------------------------------------------------
 * Phase 8 Stage 5 Multi-Page / Batch Export DTOs (SRS v1.3 API-19 Mode B)
 * Preserves V1 Mode A `ExportRequest` / `ExportResponse` unchanged (D5).
 * ------------------------------------------------------------------------- */

export const EXTENDED_PDF_PAGE_SIZES = [
  'original',
  'auto',
  'a4',
  'letter',
  'id_card',
] as const

export type ExtendedPdfPageSize = (typeof EXTENDED_PDF_PAGE_SIZES)[number]

export const MULTIPAGE_EXPORT_FORMATS = ['pdf', 'zip'] as const

export type MultipageExportFormat = (typeof MULTIPAGE_EXPORT_FORMATS)[number]

export const ZIP_ITEM_FORMATS = ['jpeg', 'png', 'pdf'] as const

export type ZipItemFormat = (typeof ZIP_ITEM_FORMATS)[number]

export const EXPORT_QUALITY_TIERS = ['compact', 'balanced', 'archival'] as const

export type ExportQualityTier = (typeof EXPORT_QUALITY_TIERS)[number]

export const EXPORT_DPI_OPTIONS = [150, 200, 300] as const

export type ExportDpi = (typeof EXPORT_DPI_OPTIONS)[number]

export const EXPORT_FIT_MODES = ['contain', 'cover', 'stretch'] as const

export type ExportFitMode = (typeof EXPORT_FIT_MODES)[number]

export const PDF_COMPRESSIONS = ['jpeg', 'flate'] as const

export type PdfCompression = (typeof PDF_COMPRESSIONS)[number]

export interface ExportSkippedItem {
  image_id: string
  reason_code: string
}

export interface MultipageExportRequest {
  page_ids?: string[] | null
  batch_id?: string | null
  format: MultipageExportFormat
  item_format?: ZipItemFormat
  quality?: number | null
  quality_tier?: ExportQualityTier | null
  dpi?: ExportDpi
  pdf_page_size?: ExtendedPdfPageSize
  fit_mode?: ExportFitMode
  compression?: PdfCompression
  png_compress_level?: number
  filename?: string | null
  naming_pattern?: string | null
}

export interface MultipageExportResponse {
  export_id: string
  download_url: string
  filename: string
  format: MultipageExportFormat
  size_bytes: number
  page_count: number
  skipped_items: ExportSkippedItem[]
}

/* -------------------------------------------------------------------------
 * Phase 9 Stage 4 Quality Assessment (API-11) & Classification (API-12) DTOs
 * All scores/confidence estimates are provisional, uncalibrated heuristics.
 * No calibrated probability field is provided.
 * ------------------------------------------------------------------------- */

export const QUALITY_TARGETS = ['original', 'warped'] as const

export type QualityTarget = (typeof QUALITY_TARGETS)[number]

export const QUALITY_SCORE_TIERS = [
  'Excellent',
  'Good',
  'Fair',
  'Poor',
  'Indeterminate',
] as const

export type QualityScoreTier = (typeof QUALITY_SCORE_TIERS)[number]

export interface BlurDiagnostics {
  laplacian_variance: number
  modified_laplacian: number
  luminance_std: number
  original_width: number
  original_height: number
  working_width: number
  working_height: number
  scale_factor: number
  is_flat: boolean
  is_too_small: boolean
  normalized_score: number | null
  normalized_score_basis: string
  tier: string
  warning: boolean
  interpretation: string
  is_provisional: boolean
  calibration_status: string
}

export interface BrightnessDiagnostics {
  mean: number
  std: number
  p5: number
  p50: number
  p95: number
  local_mean_std: number
  local_min_mean: number
  local_max_mean: number
  local_range: number
  grid_rows: number
  grid_cols: number
  normalized_score: number
  normalized_score_basis: string
  classification: string
  is_too_dark: boolean
  is_too_bright: boolean
  is_uneven: boolean
  warning: boolean
  interpretation: string
  is_provisional: boolean
  calibration_status: string
}

export interface GlareCluster {
  bbox: [number, number, number, number]
  area_px: number
  area_percent: number
  mean_luminance: number
  max_luminance: number
  surrounding_mean: number
  surrounding_contrast: number
  is_near_border: boolean
  overlaps_text_region: boolean
}

export interface OverexposureDiagnostics {
  saturated_percent: number
  interior_saturated_percent: number
  margin_saturated_percent: number
  pure_clipped_percent: number
  midtone_paper_percent: number
  dark_content_percent: number
  largest_cluster_area_percent: number
  localized_glare_cluster_count: number
  text_overlapping_glare_count: number
  clusters: GlareCluster[]
  normalized_score: number
  normalized_score_basis: string
  likely_white_background: boolean
  has_localized_glare: boolean
  is_widespread_overexposure: boolean
  text_region_clipped: boolean
  classification: string
  warning: boolean
  interpretation: string
  is_provisional: boolean
  calibration_status: string
}

export interface ContrastDiagnostics {
  rms_contrast: number
  dynamic_range: number
  p5: number
  p95: number
  michelson_global: number
  local_contrast_median: number
  local_michelson_median: number
  grid_rows: number
  grid_cols: number
  otsu_threshold: number | null
  background_mean: number | null
  foreground_mean: number | null
  foreground_fraction: number | null
  text_background_delta: number | null
  is_blank_or_uniform: boolean
  normalized_score: number | null
  normalized_score_basis: string
  is_low_dynamic_range: boolean
  is_low_rms: boolean
  is_low_separation: boolean
  is_low_local_contrast: boolean
  classification: string
  warning: boolean
  interpretation: string
  is_provisional: boolean
  calibration_status: string
}

export interface QualitySubScores {
  blur: number | null
  brightness: number | null
  overexposure: number | null
  contrast: number | null
}

export interface QualityCap {
  code: string
  cap_value: number
  evidence_keys: string[]
  reason: string
}

export interface SuggestedQualityAction {
  action_id: string
  label: string
  params: Record<string, string | number | boolean>
}

export interface QualityRecommendation {
  id: string
  dimension: string
  category: string
  priority: string
  message: string
  evidence_keys: string[]
  suggested_action: SuggestedQualityAction | null
  irreversible_loss_note: string | null
}

export interface QualityAssessRequest {
  target: QualityTarget
}

export interface QualityAssessResponse {
  target: QualityTarget
  width: number
  height: number
  algorithm_version: string
  scoring_config_version: string
  recommendations_version: string
  is_provisional: boolean
  is_calibrated: boolean
  calibration_status: string
  blur: BlurDiagnostics
  brightness: BrightnessDiagnostics
  overexposure: OverexposureDiagnostics
  contrast: ContrastDiagnostics
  sub_scores: QualitySubScores
  raw_weighted_score: number | null
  score: number | null
  tier: QualityScoreTier | string
  is_indeterminate: boolean
  indeterminate_reasons: string[]
  applied_caps: QualityCap[]
  weights: Record<string, number>
  recommendations: QualityRecommendation[]
}

export const DOCUMENT_CLASS_LABELS = [
  'Identity Cards',
  'Receipts',
  'Invoices',
  'Forms',
  'Certificates',
  'Letters',
  'General Documents',
] as const

export type DocumentClassLabel = (typeof DOCUMENT_CLASS_LABELS)[number]

export interface ClassificationRuleContribution {
  rule_id: string
  feature_keys: string[]
  weight: number
  cue_strength: number
  contribution: number
  explanation: string
}

export interface ClassificationCandidate {
  rank: number
  label: DocumentClassLabel | string
  classification_score: number
  evidence_summary: string
  contributions: ClassificationRuleContribution[]
}

export interface ClassifyResponse {
  label: DocumentClassLabel | string
  classification_score: number
  confidence_estimate: number
  margin: number
  is_uncertain: boolean
  uncertainty_reasons: string[]
  confidence_kind: 'heuristic_estimate'
  confidence_version: string
  confidence_threshold: number
  margin_threshold: number
  score_kind: string
  fallback_reason: string | null
  top_k: ClassificationCandidate[]
  all_scores: Record<string, number>
  target: QualityTarget
  width: number
  height: number
  working_width: number
  working_height: number
  scale_factor: number
  is_blank_or_low_info: boolean
  feature_version: string
  algorithm_version: string
  is_provisional: boolean
  is_calibrated: boolean
  calibration_status: string
  provisional_note: string
}
