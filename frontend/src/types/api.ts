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
 * Phase 6 V1 Scanning, Enhancement & Export DTOs (SRS v1.3 API-05/07/08/09/19/20)
 * ------------------------------------------------------------------------- */

export const IMAGE_VARIANTS = [
  'original',
  'warped',
  'warped_preview',
  'enhanced',
  'enhanced_preview',
] as const

export type ImageVariant = (typeof IMAGE_VARIANTS)[number]

export const ENHANCE_MODES = [
  'original',
  'colour',
  'grayscale',
  'otsu',
] as const

export type EnhanceMode = (typeof ENHANCE_MODES)[number]

export const EXPORT_FORMATS = ['jpeg', 'png', 'pdf'] as const

export type ExportFormat = (typeof EXPORT_FORMATS)[number]

export const PDF_PAGE_SIZES = ['auto', 'a4', 'letter'] as const

export type PdfPageSize = (typeof PDF_PAGE_SIZES)[number]

export type CornerPoint = [number, number]

export interface DetectResponse {
  corners: CornerPoint[]
  confidence: number
  auto_detected: boolean
  is_clipped: boolean
  pipeline_id: string
  pipeline_version: string
  is_provisional: boolean
  failure_reason: string | null
}

export interface ScanRequest {
  corners?: CornerPoint[] | null
  trim_margin_px?: number
}

export interface ScanResponse {
  scan_id: string
  width: number
  height: number
  preview_url: string
  ordered_corners: CornerPoint[]
  auto_detected: boolean
}

export interface EnhanceRequest {
  mode: EnhanceMode
  brightness?: number
  contrast?: number
  sharpen?: number
}

export interface EnhanceResponse {
  scan_id: string
  preview_url: string
  applied_params: {
    mode: EnhanceMode
    brightness: number
    contrast: number
    sharpen: number
  }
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
