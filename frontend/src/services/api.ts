import type {
  ApiErrorEnvelope,
  CapabilityState,
  CapabilityStatus,
  HealthResponse,
  ImageDeleteResponse,
  ImageUploadResponse,
  ReadinessCheckResult,
  ReadinessResponse,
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

  return new ApiClientError({
    message,
    code,
    status: response.status,
    correlationId,
    details,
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
