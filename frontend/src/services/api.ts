import type {
  ApiErrorEnvelope,
  BatchCancelResponse,
  BatchCreateRequest,
  BatchCreateResponse,
  BatchListResponse,
  BatchRetryRequest,
  BatchStatusResponse,
  BatchUploadResponse,
  CapabilityState,
  CapabilityStatus,
  ClassifyResponse,
  CornerPoint,
  CornersUpdateResponse,
  DetectResponse,
  EnhanceRequest,
  EnhanceResponse,
  ExportRequest,
  ExportResponse,
  HealthResponse,
  ImageDeleteResponse,
  ImageUploadResponse,
  ImageVariant,
  MultipageExportRequest,
  MultipageExportResponse,
  PageRotation,
  PagesListResponse,
  PagesUpdateRequest,
  PagesUpdateResponse,
  QualityAssessResponse,
  QualityTarget,
  ReadinessCheckResult,
  ReadinessResponse,
  ScanRequest,
  ScanResponse,
  SessionCreateRequest,
  SessionCreateResponse,
  SessionDeleteResponse,
} from '../types/api'
import { CAPABILITY_STATES } from '../types/api'

// Re-export HealthResponse for backward compatibility with Phase 2 callers.
export type { HealthResponse }

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(
  /\/+$/,
  '',
)
const API_V1_PREFIX = `${API_BASE_URL}/api/v1`

export const DEFAULT_TIMEOUT_MS = 15_000
export const UPLOAD_TIMEOUT_MS = 45_000
export const BATCH_UPLOAD_TIMEOUT_MS = 125_000
export const SCAN_TIMEOUT_MS = 45_000
export const MULTI_EXPORT_TIMEOUT_MS = 130_000
export const CSRF_COOKIE_NAME = 'scanner_csrf'
export const CSRF_HEADER_NAME = 'X-CSRF-Token'
export const REQUEST_ID_HEADER_NAME = 'X-Request-ID'

const STATE_CHANGING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])
const CAPABILITY_STATE_SET = new Set<string>(CAPABILITY_STATES)

export interface ApiClientErrorOptions {
  message: string
  code: string
  status?: number | null
  correlationId?: string | null
  details?: Record<string, unknown> | null
  retryAfterSeconds?: number | null
  isNetworkError?: boolean
  isTimeout?: boolean
  isAborted?: boolean
  cause?: unknown
}

/**
 * Uniform error thrown by API client helpers for HTTP, validation, timeout,
 * abort, malformed-payload, and network failures.
 *
 * Uses explicit fields (no parameter properties) for `erasableSyntaxOnly: true`.
 */
export class ApiClientError extends Error {
  readonly status: number | null
  readonly code: string
  readonly correlationId: string | null
  readonly details: Record<string, unknown> | null
  readonly retryAfterSeconds: number | null
  readonly isNetworkError: boolean
  readonly isTimeout: boolean
  readonly isAborted: boolean

  constructor(options: ApiClientErrorOptions) {
    super(options.message, options.cause !== undefined ? { cause: options.cause } : undefined)
    this.name = 'ApiClientError'
    this.status = options.status ?? null
    this.code = options.code
    this.correlationId = options.correlationId ?? null
    this.details = options.details ?? null
    this.retryAfterSeconds = options.retryAfterSeconds ?? null
    this.isNetworkError = options.isNetworkError ?? false
    this.isTimeout = options.isTimeout ?? false
    this.isAborted = options.isAborted ?? false
  }
}

/**
 * Generate a correlation ID using `crypto.randomUUID()`, falling back strictly
 * to `crypto.getRandomValues()` RFC 4122 UUIDv4 formatting (never `Math.random()`).
 */
export function generateRequestId(): string {
  const cryptoApi = globalThis.crypto
  if (typeof cryptoApi?.randomUUID === 'function') {
    return cryptoApi.randomUUID()
  }
  if (typeof cryptoApi?.getRandomValues === 'function') {
    const bytes = new Uint8Array(16)
    cryptoApi.getRandomValues(bytes)
    // RFC 4122 version 4 and variant 1 bit masks.
    bytes[6] = (bytes[6] & 0x0f) | 0x40
    bytes[8] = (bytes[8] & 0x3f) | 0x80
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20, 32)}`
  }
  throw new Error(
    'Cryptographically secure random generator (Web Crypto API) is unavailable.',
  )
}

/** Read a JS-readable cookie safely from `document.cookie` (e.g., `scanner_csrf`). */
export function readCookie(name: string): string | null {
  if (typeof document === 'undefined' || !document.cookie) {
    return null
  }
  const prefix = `${name}=`
  const parts = document.cookie.split(';')
  for (const part of parts) {
    const trimmed = part.trim()
    if (trimmed.startsWith(prefix)) {
      const rawValue = trimmed.slice(prefix.length)
      if (!rawValue) {
        return null
      }
      try {
        return decodeURIComponent(rawValue)
      } catch {
        return rawValue
      }
    }
  }
  return null
}

function encodePathId(value: string, label: string): string {
  const trimmed = value.trim()
  if (!trimmed) {
    throw new ApiClientError({
      message: `${label} must not be empty.`,
      code: 'invalid_identifier',
      status: null,
    })
  }
  return encodeURIComponent(trimmed)
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isCapabilityStatus(value: unknown): value is CapabilityStatus {
  if (!isPlainObject(value)) {
    return false
  }
  return (
    typeof value.available === 'boolean' &&
    typeof value.mandatory === 'boolean' &&
    typeof value.state === 'string' &&
    CAPABILITY_STATE_SET.has(value.state as CapabilityState) &&
    (value.reason === null || typeof value.reason === 'string')
  )
}

/** Runtime type guard validating the exact live Phase 4 `ReadinessResponse` schema. */
export function isReadinessResponse(value: unknown): value is ReadinessResponse {
  if (!isPlainObject(value)) {
    return false
  }
  if (
    typeof value.ready !== 'boolean' ||
    typeof value.status !== 'string' ||
    typeof value.storage_ok !== 'boolean' ||
    typeof value.ocr_available !== 'boolean' ||
    typeof value.external_ai_enabled !== 'boolean' ||
    !isPlainObject(value.engines) ||
    !isPlainObject(value.devices) ||
    !isPlainObject(value.checks)
  ) {
    return false
  }
  if (
    !isCapabilityStatus(value.devices.cpu) ||
    !isCapabilityStatus(value.devices.cuda)
  ) {
    return false
  }
  for (const engineStatus of Object.values(value.engines)) {
    if (!isCapabilityStatus(engineStatus)) {
      return false
    }
  }
  for (const checkValue of Object.values(value.checks)) {
    if (typeof checkValue !== 'boolean') {
      return false
    }
  }
  return true
}

function extractCorrelationId(
  response: Response | null,
  body: unknown,
  fallbackId: string,
): string {
  if (isPlainObject(body) && isPlainObject(body.error)) {
    const err = body.error
    if (typeof err.correlation_id === 'string' && err.correlation_id.trim()) {
      return err.correlation_id
    }
    if (typeof err.request_id === 'string' && err.request_id.trim()) {
      return err.request_id
    }
  }
  const headerId = response?.headers.get(REQUEST_ID_HEADER_NAME)
  if (headerId && headerId.trim()) {
    return headerId
  }
  return fallbackId
}

/** Parse an HTTP Retry-After header value (seconds or HTTP-date) safely. */
export function parseRetryAfterSeconds(headerValue: string | null): number | null {
  if (!headerValue) {
    return null
  }
  const trimmed = headerValue.trim()
  if (!trimmed) {
    return null
  }
  if (/^\d+(\.\d+)?$/.test(trimmed)) {
    const parsed = Number(trimmed)
    return Number.isFinite(parsed) && parsed >= 0 ? parsed : null
  }
  const targetMs = Date.parse(trimmed)
  if (!Number.isFinite(targetMs)) {
    return null
  }
  const deltaSec = (targetMs - Date.now()) / 1000
  return deltaSec > 0 ? deltaSec : 0
}

function buildErrorFromResponse(
  response: Response,
  parsedBody: unknown,
  fallbackRequestId: string,
): ApiClientError {
  const correlationId = extractCorrelationId(
    response,
    parsedBody,
    fallbackRequestId,
  )
  const envelope = isPlainObject(parsedBody)
    ? (parsedBody as unknown as Partial<ApiErrorEnvelope>)
    : null
  const detail = isPlainObject(envelope?.error) ? envelope.error : null
  const code =
    typeof detail?.code === 'string' && detail.code.trim()
      ? detail.code
      : `http_${response.status}`
  const message =
    typeof detail?.message === 'string' && detail.message.trim()
      ? detail.message
      : `Backend request failed (${response.status}).`
  const details = isPlainObject(detail?.details) ? detail.details : null
  const retryAfterSeconds = parseRetryAfterSeconds(
    response.headers.get('Retry-After'),
  )

  return new ApiClientError({
    message,
    code,
    status: response.status,
    correlationId,
    details,
    retryAfterSeconds,
  })
}

async function parseJsonSafe(response: Response): Promise<{
  ok: boolean
  data: unknown
}> {
  const text = await response.text()
  if (!text) {
    return { ok: false, data: null }
  }
  try {
    return { ok: true, data: JSON.parse(text) as unknown }
  } catch {
    return { ok: false, data: null }
  }
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: BodyInit
  headers?: HeadersInit
  signal?: AbortSignal
  timeoutMs?: number
}

interface RawFetchResult {
  response: Response
  parsed: { ok: boolean; data: unknown }
  requestId: string
}

async function executeRequest(
  url: string,
  options: RequestOptions = {},
): Promise<RawFetchResult> {
  const method = options.method ?? 'GET'
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS
  const externalSignal = options.signal
  const requestId = generateRequestId()

  // Pre-aborted external signal short-circuits without issuing a network request.
  if (externalSignal?.aborted) {
    throw new ApiClientError({
      message: 'Request was cancelled.',
      code: 'request_aborted',
      correlationId: requestId,
      isAborted: true,
      isTimeout: false,
    })
  }

  const headers = new Headers(options.headers)
  if (!headers.has(REQUEST_ID_HEADER_NAME)) {
    headers.set(REQUEST_ID_HEADER_NAME, requestId)
  }
  if (STATE_CHANGING_METHODS.has(method)) {
    const csrfToken = readCookie(CSRF_COOKIE_NAME)
    if (csrfToken && !headers.has(CSRF_HEADER_NAME)) {
      headers.set(CSRF_HEADER_NAME, csrfToken)
    }
  }

  const controller = new AbortController()
  // First-abort-cause ownership (API-01): a later abort event must never
  // overwrite the original cause (e.g., external cancel after timeout).
  let abortCause: 'timeout' | 'external' | null = null

  const abortWith = (cause: 'timeout' | 'external'): void => {
    if (abortCause !== null) {
      return
    }
    abortCause = cause
    controller.abort()
  }

  const onExternalAbort = (): void => {
    abortWith('external')
  }

  const timeoutId = setTimeout(() => {
    abortWith('timeout')
  }, timeoutMs)

  externalSignal?.addEventListener('abort', onExternalAbort, { once: true })

  try {
    const response = await fetch(url, {
      method,
      headers,
      body: options.body,
      credentials: 'same-origin',
      signal: controller.signal,
    })
    const parsed = await parseJsonSafe(response)
    return { response, parsed, requestId }
  } catch (err) {
    // Preserve first abort cause exclusively.
    if (abortCause === 'external') {
      throw new ApiClientError({
        message: 'Request was cancelled.',
        code: 'request_aborted',
        correlationId: requestId,
        isAborted: true,
        isTimeout: false,
        cause: err,
      })
    }

    if (abortCause === 'timeout') {
      throw new ApiClientError({
        message: `Request timed out after ${timeoutMs} ms.`,
        code: 'client_timeout',
        correlationId: requestId,
        isTimeout: true,
        isAborted: false,
        cause: err,
      })
    }

    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new ApiClientError({
        message: 'Request was cancelled.',
        code: 'request_aborted',
        correlationId: requestId,
        isAborted: true,
        isTimeout: false,
        cause: err,
      })
    }

    throw new ApiClientError({
      message: 'Unable to reach the configured Document Scanner backend.',
      code: 'network_error',
      correlationId: requestId,
      isNetworkError: true,
      cause: err,
    })
  } finally {
    clearTimeout(timeoutId)
    externalSignal?.removeEventListener('abort', onExternalAbort)
  }
}

/**
 * Lightweight backend liveness probe (`GET /api/v1/health`, SRS v1.3 `API-01`).
 * Preserves zero-argument backward compatibility: `getHealth()` and `getHealth(signal)`.
 */
export async function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/health`,
    { method: 'GET', signal },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (!parsed.ok || !isPlainObject(parsed.data)) {
    throw new ApiClientError({
      message: 'Backend health response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, null, requestId),
    })
  }

  return parsed.data as unknown as HealthResponse
}

/**
 * Backend readiness probe (`GET /api/v1/ready`, SRS v1.3 `API-01`).
 *
 * Canonical contract (`ReadinessCheckResult`):
 * - HTTP 200 with valid `ReadinessResponse` -> resolves `{ httpStatus: 200, data }`.
 * - HTTP 503 with valid `ReadinessResponse` -> resolves `{ httpStatus: 503, data }`
 *   (expected `not_ready` state; does NOT throw and does NOT mean backend is down).
 * - HTTP 503 with `ErrorResponse` (e.g., `server_busy`), unexpected status,
 *   malformed/non-JSON body, or network/timeout error -> throws `ApiClientError`.
 */
export async function getReadiness(
  signal?: AbortSignal,
): Promise<ReadinessCheckResult> {
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/ready`,
    { method: 'GET', signal },
  )

  if (response.status === 200 || response.status === 503) {
    if (parsed.ok && isReadinessResponse(parsed.data)) {
      return {
        httpStatus: response.status,
        data: parsed.data,
      }
    }

    if (response.status === 503 && isPlainObject(parsed.data) && isPlainObject(parsed.data.error)) {
      throw buildErrorFromResponse(response, parsed.data, requestId)
    }

    throw new ApiClientError({
      message: 'Backend readiness response did not match the expected contract.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  throw buildErrorFromResponse(response, parsed.data, requestId)
}

/** Create an ephemeral UUIDv4 session (`POST /api/v1/sessions`, SRS v1.3 `API-02`). */
export async function createSession(
  body?: SessionCreateRequest,
  signal?: AbortSignal,
): Promise<SessionCreateResponse> {
  const hasBody = body !== undefined
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions`,
    {
      method: 'POST',
      headers: hasBody ? { 'Content-Type': 'application/json' } : undefined,
      body: hasBody ? JSON.stringify(body) : undefined,
      signal,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    typeof parsed.data.session_id !== 'string'
  ) {
    throw new ApiClientError({
      message: 'Backend session creation response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as SessionCreateResponse
}

/** Delete an ephemeral session (`DELETE /api/v1/sessions/{sid}`, SRS v1.3 `API-03`). */
export async function deleteSession(
  sessionId: string,
  signal?: AbortSignal,
): Promise<SessionDeleteResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}`,
    { method: 'DELETE', signal },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (!parsed.ok || !isPlainObject(parsed.data)) {
    throw new ApiClientError({
      message: 'Backend session deletion response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as SessionDeleteResponse
}

/**
 * Upload a single validated image (`POST /api/v1/sessions/{sid}/images`, SRS v1.3 `API-04`).
 * Leaves `Content-Type` unset so the browser attaches the multipart boundary.
 */
export async function uploadImage(
  sessionId: string,
  file: File,
  signal?: AbortSignal,
): Promise<ImageUploadResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const formData = new FormData()
  formData.append('file', file)

  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/images`,
    {
      method: 'POST',
      body: formData,
      signal,
      timeoutMs: UPLOAD_TIMEOUT_MS,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    typeof parsed.data.image_id !== 'string' ||
    typeof parsed.data.preview_url !== 'string'
  ) {
    throw new ApiClientError({
      message: 'Backend image upload response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as ImageUploadResponse
}

/**
 * Build a URL-encoded image retrieval URL (`GET /api/v1/sessions/{sid}/images/{iid}`,
 * SRS v1.3 `API-05`). Does not send a `variant` query parameter in Phase 5.
 */
export function buildImageUrl(sessionId: string, imageId: string): string {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const encodedImageId = encodePathId(imageId, 'Image ID')
  return `${API_V1_PREFIX}/sessions/${encodedSessionId}/images/${encodedImageId}`
}

/** Delete an uploaded image (`DELETE /api/v1/sessions/{sid}/images/{iid}`, SRS v1.3 `API-06`). */
export async function deleteImage(
  sessionId: string,
  imageId: string,
  signal?: AbortSignal,
): Promise<ImageDeleteResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const encodedImageId = encodePathId(imageId, 'Image ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/images/${encodedImageId}`,
    { method: 'DELETE', signal },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (!parsed.ok || !isPlainObject(parsed.data)) {
    throw new ApiClientError({
      message: 'Backend image deletion response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as ImageDeleteResponse
}

/* -------------------------------------------------------------------------
 * Phase 6 V1 Scanning, Enhancement & Export API helpers
 * ------------------------------------------------------------------------- */

/**
 * Build a URL-encoded image variant retrieval URL (`GET .../images/{iid}?variant=`,
 * SRS v1.3 `API-05`). Preserves `buildImageUrl()` for `original`.
 */
export function buildVariantImageUrl(
  sessionId: string,
  imageId: string,
  variant: ImageVariant,
): string {
  const base = buildImageUrl(sessionId, imageId)
  if (variant === 'original') {
    return base
  }
  return `${base}?variant=${encodeURIComponent(variant)}`
}

/** Run provisional classical V1 boundary detection (`POST .../detect`, `API-07`). */
export async function detectDocument(
  sessionId: string,
  imageId: string,
  signal?: AbortSignal,
): Promise<DetectResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const encodedImageId = encodePathId(imageId, 'Image ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/images/${encodedImageId}/detect`,
    { method: 'POST', signal, timeoutMs: SCAN_TIMEOUT_MS },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    !Array.isArray(parsed.data.corners) ||
    typeof parsed.data.auto_detected !== 'boolean'
  ) {
    throw new ApiClientError({
      message: 'Backend detection response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as DetectResponse
}

/** Warp full-res original via 4-point homography (`POST .../scan`, `API-08`). */
export async function scanDocument(
  sessionId: string,
  imageId: string,
  body?: ScanRequest,
  signal?: AbortSignal,
): Promise<ScanResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const encodedImageId = encodePathId(imageId, 'Image ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/images/${encodedImageId}/scan`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body ?? {}),
      signal,
      timeoutMs: SCAN_TIMEOUT_MS,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    typeof parsed.data.scan_id !== 'string' ||
    typeof parsed.data.preview_url !== 'string'
  ) {
    throw new ApiClientError({
      message: 'Backend scan response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as ScanResponse
}

/** Validate and persist manual corners (`PUT .../corners`, `API-10`). */
export async function updateCorners(
  sessionId: string,
  imageId: string,
  corners: CornerPoint[],
  signal?: AbortSignal,
): Promise<CornersUpdateResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const encodedImageId = encodePathId(imageId, 'Image ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/images/${encodedImageId}/corners`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ corners }),
      signal,
      timeoutMs: SCAN_TIMEOUT_MS,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    !Array.isArray(parsed.data.corners) ||
    typeof parsed.data.is_valid !== 'boolean'
  ) {
    throw new ApiClientError({
      message: 'Backend corners update response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as CornersUpdateResponse
}

/** Apply enhancement to cached warped scan (`POST .../enhance`, `API-09`). */
export async function enhanceDocument(
  sessionId: string,
  imageId: string,
  body: EnhanceRequest,
  signal?: AbortSignal,
): Promise<EnhanceResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const encodedImageId = encodePathId(imageId, 'Image ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/images/${encodedImageId}/enhance`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
      timeoutMs: SCAN_TIMEOUT_MS,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    typeof parsed.data.scan_id !== 'string' ||
    typeof parsed.data.preview_url !== 'string'
  ) {
    throw new ApiClientError({
      message: 'Backend enhancement response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as EnhanceResponse
}

/** Generate a single-page JPEG, PNG, or PDF export (`POST .../export`, `API-19`). */
export async function exportDocument(
  sessionId: string,
  body: ExportRequest,
  signal?: AbortSignal,
): Promise<ExportResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/export`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
      timeoutMs: SCAN_TIMEOUT_MS,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    typeof parsed.data.export_id !== 'string' ||
    typeof parsed.data.download_url !== 'string'
  ) {
    throw new ApiClientError({
      message: 'Backend export response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as ExportResponse
}

/** Build a URL-encoded export download URL (`GET .../exports/{eid}`, `API-20`). */
export function buildExportDownloadUrl(
  sessionId: string,
  exportId: string,
): string {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const encodedExportId = encodePathId(exportId, 'Export ID')
  return `${API_V1_PREFIX}/sessions/${encodedSessionId}/exports/${encodedExportId}`
}

/* -------------------------------------------------------------------------
 * Phase 8 Stage 4 Batch Upload, Batch Queue & Multi-Page API helpers
 * (SRS v1.3 API-04b, API-05 thumbnail, API-15/16/17/15b, API-18)
 * ------------------------------------------------------------------------- */

/**
 * Upload a chunk of images sequentially via `POST .../images/batch` (`API-04b`).
 * Leaves `Content-Type` unset so the browser attaches the multipart boundary.
 */
export async function uploadImagesBatch(
  sessionId: string,
  files: readonly File[],
  signal?: AbortSignal,
): Promise<BatchUploadResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const formData = new FormData()
  for (const file of files) {
    formData.append('files', file)
  }

  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/images/batch`,
    {
      method: 'POST',
      body: formData,
      signal,
      timeoutMs: BATCH_UPLOAD_TIMEOUT_MS,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    !Array.isArray(parsed.data.results) ||
    typeof parsed.data.total !== 'number'
  ) {
    throw new ApiClientError({
      message: 'Backend batch upload response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as BatchUploadResponse
}

/** Build a lazy thumbnail URL with optional rotation & cache-busting revision (`API-05`). */
export function buildThumbnailUrl(
  sessionId: string,
  imageId: string,
  rot: PageRotation = 0,
  rev = 0,
): string {
  const base = buildImageUrl(sessionId, imageId)
  return `${base}?variant=thumbnail&rot=${encodeURIComponent(String(rot))}&rev=${encodeURIComponent(String(rev))}`
}

/** Submit a batch scan job (`POST .../batches`, `API-15`, `202 Accepted`). */
export async function createBatch(
  sessionId: string,
  body: BatchCreateRequest,
  signal?: AbortSignal,
): Promise<BatchCreateResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/batches`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    typeof parsed.data.batch_id !== 'string' ||
    typeof parsed.data.job_id !== 'string'
  ) {
    throw new ApiClientError({
      message: 'Backend batch creation response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as BatchCreateResponse
}

/** List batch summaries for a session (`GET .../batches`, `API-16`, `touch=False`). */
export async function listBatches(
  sessionId: string,
  signal?: AbortSignal,
): Promise<BatchListResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/batches`,
    { method: 'GET', signal },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    !Array.isArray(parsed.data.batches)
  ) {
    throw new ApiClientError({
      message: 'Backend batch list response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as BatchListResponse
}

/** Poll a single batch status snapshot (`GET .../batches/{bid}`, `API-16`, `touch=False`). */
export async function getBatchStatus(
  sessionId: string,
  batchId: string,
  signal?: AbortSignal,
): Promise<BatchStatusResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const encodedBatchId = encodePathId(batchId, 'Batch ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/batches/${encodedBatchId}`,
    { method: 'GET', signal },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    typeof parsed.data.batch_id !== 'string' ||
    !Array.isArray(parsed.data.items) ||
    !isPlainObject(parsed.data.progress)
  ) {
    throw new ApiClientError({
      message: 'Backend batch status response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as BatchStatusResponse
}

/** Cooperatively cancel a queued or running batch (`POST .../cancel`, `API-17`). */
export async function cancelBatch(
  sessionId: string,
  batchId: string,
  signal?: AbortSignal,
): Promise<BatchCancelResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const encodedBatchId = encodePathId(batchId, 'Batch ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/batches/${encodedBatchId}/cancel`,
    { method: 'POST', signal },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    typeof parsed.data.batch_id !== 'string' ||
    typeof parsed.data.status !== 'string'
  ) {
    throw new ApiClientError({
      message: 'Backend batch cancel response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as BatchCancelResponse
}

/** Retry failed/cancelled items from a terminal batch (`POST .../retry`, `API-15b`, `202`). */
export async function retryBatch(
  sessionId: string,
  batchId: string,
  body?: BatchRetryRequest,
  signal?: AbortSignal,
): Promise<BatchCreateResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const encodedBatchId = encodePathId(batchId, 'Batch ID')
  const hasBody = body !== undefined
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/batches/${encodedBatchId}/retry`,
    {
      method: 'POST',
      headers: hasBody ? { 'Content-Type': 'application/json' } : undefined,
      body: hasBody ? JSON.stringify(body) : undefined,
      signal,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    typeof parsed.data.batch_id !== 'string' ||
    typeof parsed.data.job_id !== 'string'
  ) {
    throw new ApiClientError({
      message: 'Backend batch retry response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as BatchCreateResponse
}

/** Retrieve ordered multi-page stack (`GET .../pages`, `API-18`). */
export async function getPages(
  sessionId: string,
  signal?: AbortSignal,
): Promise<PagesListResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/pages`,
    { method: 'GET', signal },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    !Array.isArray(parsed.data.pages)
  ) {
    throw new ApiClientError({
      message: 'Backend pages list response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as PagesListResponse
}

/** Apply an atomic page stack action (`PUT .../pages`, `API-18`). */
export async function updatePages(
  sessionId: string,
  body: PagesUpdateRequest,
  signal?: AbortSignal,
): Promise<PagesUpdateResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/pages`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (
    !parsed.ok ||
    !isPlainObject(parsed.data) ||
    !Array.isArray(parsed.data.pages)
  ) {
    throw new ApiClientError({
      message: 'Backend pages update response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data as unknown as PagesUpdateResponse
}

function isMultipageExportResponse(
  value: unknown,
): value is MultipageExportResponse {
  if (!isPlainObject(value)) {
    return false
  }
  if (
    typeof value.export_id !== 'string' ||
    !value.export_id.trim() ||
    typeof value.download_url !== 'string' ||
    !value.download_url.trim() ||
    typeof value.filename !== 'string' ||
    !value.filename.trim() ||
    (value.format !== 'pdf' && value.format !== 'zip') ||
    typeof value.size_bytes !== 'number' ||
    !Number.isInteger(value.size_bytes) ||
    value.size_bytes < 1 ||
    typeof value.page_count !== 'number' ||
    !Number.isInteger(value.page_count) ||
    value.page_count < 1 ||
    !Array.isArray(value.skipped_items)
  ) {
    return false
  }
  for (const item of value.skipped_items) {
    if (
      !isPlainObject(item) ||
      typeof item.image_id !== 'string' ||
      !item.image_id.trim() ||
      typeof item.reason_code !== 'string' ||
      !item.reason_code.trim()
    ) {
      return false
    }
  }
  return true
}

/**
 * Generate a multi-page PDF or bulk ZIP export (`POST .../export`, `API-19` Mode B).
 * Uses `MULTI_EXPORT_TIMEOUT_MS` (130 s) to cover backend `export_timeout_seconds` (120 s)
 * while leaving V1 Mode A `exportDocument()` unchanged.
 */
export async function exportMultipage(
  sessionId: string,
  body: MultipageExportRequest,
  signal?: AbortSignal,
): Promise<MultipageExportResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/export`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
      timeoutMs: MULTI_EXPORT_TIMEOUT_MS,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (!parsed.ok || !isMultipageExportResponse(parsed.data)) {
    throw new ApiClientError({
      message: 'Backend multi-page export response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data
}

/* -------------------------------------------------------------------------
 * Phase 9 Stage 4 Quality Assessment (API-11) & Classification (API-12) helpers
 * ------------------------------------------------------------------------- */

export function isQualityAssessResponse(
  value: unknown,
): value is QualityAssessResponse {
  if (!isPlainObject(value)) {
    return false
  }
  return (
    (value.target === 'original' || value.target === 'warped') &&
    typeof value.width === 'number' &&
    typeof value.height === 'number' &&
    typeof value.tier === 'string' &&
    typeof value.is_provisional === 'boolean' &&
    typeof value.is_calibrated === 'boolean' &&
    typeof value.calibration_status === 'string' &&
    isPlainObject(value.sub_scores) &&
    isPlainObject(value.blur) &&
    isPlainObject(value.brightness) &&
    isPlainObject(value.overexposure) &&
    isPlainObject(value.contrast) &&
    Array.isArray(value.recommendations) &&
    Array.isArray(value.applied_caps)
  )
}

/** Run read-only quality assessment (`POST .../quality`, SRS v1.3 `API-11`). */
export async function assessImageQuality(
  sessionId: string,
  imageId: string,
  target: QualityTarget = 'warped',
  signal?: AbortSignal,
): Promise<QualityAssessResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const encodedImageId = encodePathId(imageId, 'Image ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/images/${encodedImageId}/quality`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target }),
      signal,
      timeoutMs: SCAN_TIMEOUT_MS,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (!parsed.ok || !isQualityAssessResponse(parsed.data)) {
    throw new ApiClientError({
      message: 'Backend quality assessment response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data
}

export function isClassifyResponse(value: unknown): value is ClassifyResponse {
  if (!isPlainObject(value)) {
    return false
  }
  return (
    typeof value.label === 'string' &&
    typeof value.classification_score === 'number' &&
    typeof value.confidence_estimate === 'number' &&
    typeof value.margin === 'number' &&
    typeof value.is_uncertain === 'boolean' &&
    value.confidence_kind === 'heuristic_estimate' &&
    (value.target === 'original' || value.target === 'warped') &&
    typeof value.is_provisional === 'boolean' &&
    typeof value.is_calibrated === 'boolean' &&
    Array.isArray(value.top_k) &&
    isPlainObject(value.all_scores)
  )
}

/** Run read-only seven-class classification (`POST .../classify`, SRS v1.3 `API-12`). */
export async function classifyDocumentImage(
  sessionId: string,
  imageId: string,
  signal?: AbortSignal,
): Promise<ClassifyResponse> {
  const encodedSessionId = encodePathId(sessionId, 'Session ID')
  const encodedImageId = encodePathId(imageId, 'Image ID')
  const { response, parsed, requestId } = await executeRequest(
    `${API_V1_PREFIX}/sessions/${encodedSessionId}/images/${encodedImageId}/classify`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
      signal,
      timeoutMs: SCAN_TIMEOUT_MS,
    },
  )

  if (!response.ok) {
    throw buildErrorFromResponse(response, parsed.data, requestId)
  }

  if (!parsed.ok || !isClassifyResponse(parsed.data)) {
    throw new ApiClientError({
      message: 'Backend classification response was invalid.',
      code: 'invalid_response',
      status: response.status,
      correlationId: extractCorrelationId(response, parsed.data, requestId),
    })
  }

  return parsed.data
}
