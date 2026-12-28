import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ApiClientError,
  buildImageUrl,
  createSession,
  deleteImage,
  deleteSession,
  exportMultipage,
  generateRequestId,
  getHealth,
  getReadiness,
  uploadImage,
} from './api'
import type { ReadinessResponse } from '../types/api'

const SAMPLE_READINESS_NOT_READY: ReadinessResponse = {
  ready: false,
  status: 'not_ready',
  storage_ok: true,
  engines: {
    classical_cv: {
      available: false,
      mandatory: true,
      state: 'unavailable',
      reason: 'missing:cv2,numpy',
    },
    deep_learning: {
      available: false,
      mandatory: false,
      state: 'unavailable',
      reason: 'not_installed',
    },
    ocr: {
      available: false,
      mandatory: false,
      state: 'unavailable',
      reason: 'not_installed',
    },
  },
  devices: {
    cpu: { available: true, mandatory: true, state: 'operational', reason: null },
    cuda: {
      available: false,
      mandatory: false,
      state: 'unavailable',
      reason: 'not_installed',
    },
  },
  ocr_available: false,
  external_ai_enabled: false,
  checks: { storage: true, classical_cv: false, cpu: true },
}

function jsonResponse(
  body: unknown,
  init: ResponseInit = {},
): Response {
  return new Response(JSON.stringify(body), {
    status: init.status ?? 200,
    headers: { 'Content-Type': 'application/json', ...init.headers },
  })
}

describe('services/api', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    document.cookie = 'scanner_csrf=; Max-Age=0; path=/'
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('supports zero-argument getHealth() backward compatibility', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        status: 'healthy',
        service: 'document-scanner-api',
        version: '0.1.0',
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const result = await getHealth()
    expect(result.status).toBe('healthy')
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/health')
    expect(init.credentials).toBe('same-origin')
    expect((init.headers as Headers).get('X-Request-ID')).toBeTruthy()
  })

  it('supports getHealth(signal) cancellation without reporting timeout', async () => {
    const fetchMock = vi.fn().mockImplementation(
      (_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => {
          init.signal?.addEventListener('abort', () => {
            reject(new DOMException('Aborted', 'AbortError'))
          })
        }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const controller = new AbortController()
    const promise = getHealth(controller.signal)
    controller.abort()

    await expect(promise).rejects.toMatchObject({
      name: 'ApiClientError',
      isAborted: true,
      isTimeout: false,
      code: 'request_aborted',
    })
  })

  it('returns canonical ReadinessCheckResult on both 200 and 503 valid payloads', async () => {
    const readyPayload: ReadinessResponse = {
      ...SAMPLE_READINESS_NOT_READY,
      ready: true,
      status: 'ready',
      engines: {
        ...SAMPLE_READINESS_NOT_READY.engines,
        classical_cv: {
          available: true,
          mandatory: true,
          state: 'operational',
          reason: null,
        },
      },
      checks: { storage: true, classical_cv: true, cpu: true },
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(readyPayload, { status: 200 }))
      .mockResolvedValueOnce(
        jsonResponse(SAMPLE_READINESS_NOT_READY, { status: 503 }),
      )
    vi.stubGlobal('fetch', fetchMock)

    const okResult = await getReadiness()
    expect(okResult).toEqual({ httpStatus: 200, data: readyPayload })

    const notReadyResult = await getReadiness()
    expect(notReadyResult).toEqual({
      httpStatus: 503,
      data: SAMPLE_READINESS_NOT_READY,
    })
  })

  it('throws ApiClientError on 503 ErrorResponse, malformed payload, or 500', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse(
          {
            error: {
              code: 'server_busy',
              message: 'Server busy.',
              correlation_id: 'cid-busy',
            },
          },
          { status: 503 },
        ),
      )
      .mockResolvedValueOnce(new Response('not-json', { status: 503 }))
      .mockResolvedValueOnce(jsonResponse({ ready: 'invalid' }, { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(getReadiness()).rejects.toMatchObject({
      status: 503,
      code: 'server_busy',
      correlationId: 'cid-busy',
    })
    await expect(getReadiness()).rejects.toMatchObject({
      status: 503,
      code: 'invalid_response',
    })
    await expect(getReadiness()).rejects.toMatchObject({
      status: 200,
      code: 'invalid_response',
    })
  })

  it('short-circuits pre-aborted external signal without calling fetch', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)

    const controller = new AbortController()
    controller.abort()

    await expect(getHealth(controller.signal)).rejects.toMatchObject({
      isAborted: true,
      isTimeout: false,
      code: 'request_aborted',
    })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('distinguishes client timeout from caller cancellation and cleans up timer/listener', async () => {
    vi.useFakeTimers()
    const clearTimeoutSpy = vi.spyOn(globalThis, 'clearTimeout')
    const fetchMock = vi.fn().mockImplementation(
      (_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => {
          init.signal?.addEventListener('abort', () => {
            reject(new DOMException('Aborted', 'AbortError'))
          })
        }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const controller = new AbortController()
    const removeListenerSpy = vi.spyOn(controller.signal, 'removeEventListener')

    const promise = getHealth(controller.signal)
    const assertion = expect(promise).rejects.toMatchObject({
      isTimeout: true,
      isAborted: false,
      code: 'client_timeout',
    })
    await vi.advanceTimersByTimeAsync(15_000)
    await assertion

    expect(clearTimeoutSpy).toHaveBeenCalled()
    expect(removeListenerSpy).toHaveBeenCalledWith('abort', expect.any(Function))
  })

  it('keeps timeout classification when external cancellation fires after timeout (API-01)', async () => {
    vi.useFakeTimers()
    let rejectFetch!: (reason: unknown) => void
    const fetchMock = vi.fn().mockImplementation(
      () =>
        new Promise((_resolve, reject) => {
          rejectFetch = reject
        }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const controller = new AbortController()
    const removeListenerSpy = vi.spyOn(controller.signal, 'removeEventListener')
    const clearTimeoutSpy = vi.spyOn(globalThis, 'clearTimeout')

    const promise = getHealth(controller.signal)
    // Timeout fires first; fetch rejection is delayed.
    await vi.advanceTimersByTimeAsync(15_000)
    // External abort fires afterward before rejection settles.
    controller.abort()
    rejectFetch(new DOMException('Aborted', 'AbortError'))

    await expect(promise).rejects.toMatchObject({
      isTimeout: true,
      isAborted: false,
      code: 'client_timeout',
    })
    expect(clearTimeoutSpy).toHaveBeenCalled()
    expect(removeListenerSpy).toHaveBeenCalledWith('abort', expect.any(Function))
  })

  it('cleans up timer and external listener on success, HTTP failure, and external abort (API-01)', async () => {
    const clearTimeoutSpy = vi.spyOn(globalThis, 'clearTimeout')

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse({ status: 'healthy', service: 'api', version: '0.1.0' }),
      )
      .mockResolvedValueOnce(
        jsonResponse(
          { error: { code: 'internal_error', message: 'fail' } },
          { status: 500 },
        ),
      )
      .mockImplementationOnce(
        (_url: string, init: RequestInit) =>
          new Promise((_resolve, reject) => {
            init.signal?.addEventListener('abort', () => {
              reject(new DOMException('Aborted', 'AbortError'))
            })
          }),
      )
    vi.stubGlobal('fetch', fetchMock)

    const c1 = new AbortController()
    const r1 = vi.spyOn(c1.signal, 'removeEventListener')
    await getHealth(c1.signal)
    expect(r1).toHaveBeenCalledWith('abort', expect.any(Function))

    const c2 = new AbortController()
    const r2 = vi.spyOn(c2.signal, 'removeEventListener')
    await expect(getHealth(c2.signal)).rejects.toMatchObject({ status: 500 })
    expect(r2).toHaveBeenCalledWith('abort', expect.any(Function))

    const c3 = new AbortController()
    const r3 = vi.spyOn(c3.signal, 'removeEventListener')
    const p3 = getHealth(c3.signal)
    c3.abort()
    await expect(p3).rejects.toMatchObject({ isAborted: true, isTimeout: false })
    expect(r3).toHaveBeenCalledWith('abort', expect.any(Function))
    expect(clearTimeoutSpy.mock.calls.length).toBeGreaterThanOrEqual(3)
  })

  it('URL-encodes sessionId and imageId in all path builders and endpoints', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse(
          {
            image_id: 'img-1',
            width: 100,
            height: 200,
            format: 'PNG',
            preview_url: '/api/v1/sessions/a%2Fb/images/img-1',
          },
          { status: 201 },
        ),
      )
      .mockResolvedValueOnce(
        jsonResponse({ image_id: 'img/2', deleted: true }, { status: 200 }),
      )
      .mockResolvedValueOnce(
        jsonResponse(
          { session_id: 'a/b', deleted: true, files_removed: 0 },
          { status: 200 },
        ),
      )
    vi.stubGlobal('fetch', fetchMock)

    const file = new File([new Uint8Array([1, 2, 3])], 'test.png', {
      type: 'image/png',
    })
    await uploadImage('a/b c', file)
    await deleteImage('a/b', 'img/2?x=1')
    await deleteSession('a/b')

    expect(buildImageUrl('a/b', 'img/2?x=1')).toBe(
      '/api/v1/sessions/a%2Fb/images/img%2F2%3Fx%3D1',
    )
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/sessions/a%2Fb%20c/images')
    expect(fetchMock.mock.calls[0][1].body).toBeInstanceOf(FormData)
    expect(fetchMock.mock.calls[1][0]).toBe(
      '/api/v1/sessions/a%2Fb/images/img%2F2%3Fx%3D1',
    )
    expect(fetchMock.mock.calls[2][0]).toBe('/api/v1/sessions/a%2Fb')
  })

  it('attaches decoded X-CSRF-Token from scanner_csrf on state-changing requests only', async () => {
    document.cookie = 'scanner_csrf=tok%2B123; path=/'
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse({ status: 'healthy', service: 'api', version: '0.1.0' }),
      )
      .mockResolvedValueOnce(
        jsonResponse(
          {
            session_id: '11111111-1111-4111-8111-111111111111',
            created_at: '2026-12-25T00:00:00Z',
            expires_at: '2026-12-25T00:30:00Z',
          },
          { status: 201 },
        ),
      )
    vi.stubGlobal('fetch', fetchMock)

    await getHealth()
    await createSession()

    const getHeaders = fetchMock.mock.calls[0][1].headers as Headers
    const postHeaders = fetchMock.mock.calls[1][1].headers as Headers
    expect(getHeaders.get('X-CSRF-Token')).toBeNull()
    expect(postHeaders.get('X-CSRF-Token')).toBe('tok+123')
  })

  it('uses crypto.getRandomValues UUIDv4 fallback when randomUUID is unavailable and never calls Math.random', () => {
    const mathRandomSpy = vi.spyOn(Math, 'random')
    const originalCrypto = globalThis.crypto
    const getRandomValues = vi.fn((arr: Uint8Array) => {
      for (let i = 0; i < arr.length; i += 1) {
        arr[i] = (i * 17) & 0xff
      }
      return arr
    })
    vi.stubGlobal('crypto', { getRandomValues })

    const uuid = generateRequestId()
    expect(uuid).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
    )
    expect(getRandomValues).toHaveBeenCalledTimes(1)
    expect(mathRandomSpy).not.toHaveBeenCalled()

    vi.stubGlobal('crypto', originalCrypto)
  })

  it('parses correlation_id with fallback to request_id and X-Request-ID header', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse(
          { error: { code: 'bad', message: 'err', correlation_id: 'corr-1' } },
          { status: 400 },
        ),
      )
      .mockResolvedValueOnce(
        jsonResponse(
          { error: { code: 'bad', message: 'err', request_id: 'req-2' } },
          { status: 400 },
        ),
      )
      .mockResolvedValueOnce(
        jsonResponse(
          { error: { code: 'bad', message: 'err' } },
          { status: 400, headers: { 'X-Request-ID': 'hdr-3' } },
        ),
      )
    vi.stubGlobal('fetch', fetchMock)

    await expect(getHealth()).rejects.toSatisfy(
      (err: unknown) =>
        err instanceof ApiClientError && err.correlationId === 'corr-1',
    )
    await expect(getHealth()).rejects.toSatisfy(
      (err: unknown) =>
        err instanceof ApiClientError && err.correlationId === 'req-2',
    )
    await expect(getHealth()).rejects.toSatisfy(
      (err: unknown) =>
        err instanceof ApiClientError && err.correlationId === 'hdr-3',
    )
  })

  it('validates exportMultipage responses strictly and rejects malformed payloads (L-S5-02)', async () => {
    const valid = {
      export_id: 'exp-1',
      download_url: '/api/v1/sessions/s1/exports/exp-1',
      filename: 'bundle.pdf',
      format: 'pdf',
      size_bytes: 1024,
      page_count: 2,
      skipped_items: [{ image_id: 'img-skip', reason_code: 'scan_required' }],
    }
    const malformedCases: Array<Record<string, unknown>> = [
      { ...valid, skipped_items: undefined },
      { ...valid, skipped_items: 'not-an-array' },
      { ...valid, page_count: undefined },
      { ...valid, page_count: 0 },
      { ...valid, page_count: 1.5 },
      { ...valid, size_bytes: 0 },
      { ...valid, format: 'jpeg' },
      { ...valid, filename: '   ' },
      { ...valid, skipped_items: [{ image_id: 'img-1' }] },
      { ...valid, skipped_items: [{ image_id: '', reason_code: 'scan_required' }] },
      { ...valid, skipped_items: [null] },
    ]

    const fetchMock = vi.fn().mockResolvedValueOnce(jsonResponse(valid, { status: 201 }))
    for (const payload of malformedCases) {
      fetchMock.mockResolvedValueOnce(jsonResponse(payload, { status: 201 }))
    }
    vi.stubGlobal('fetch', fetchMock)

    const ok = await exportMultipage('s1', {
      page_ids: ['p1', 'p2'],
      format: 'pdf',
    })
    expect(ok).toEqual(valid)

    for (let i = 0; i < malformedCases.length; i += 1) {
      await expect(
        exportMultipage('s1', { page_ids: ['p1'], format: 'pdf' }),
      ).rejects.toSatisfy(
        (err: unknown) =>
          err instanceof ApiClientError && err.code === 'invalid_response',
      )
    }
  })
})
