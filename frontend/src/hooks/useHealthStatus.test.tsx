import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiClientError, getHealth, getReadiness } from '../services/api'
import { useHealthStatus } from './useHealthStatus'

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    getHealth: vi.fn(),
    getReadiness: vi.fn(),
  }
})

const READY_RESULT = {
  httpStatus: 200 as const,
  data: {
    ready: true,
    status: 'ready',
    storage_ok: true,
    engines: {
      classical_cv: {
        available: true,
        mandatory: true,
        state: 'operational' as const,
        reason: null,
      },
    },
    devices: {
      cpu: {
        available: true,
        mandatory: true,
        state: 'operational' as const,
        reason: null,
      },
      cuda: {
        available: false,
        mandatory: false,
        state: 'unavailable' as const,
        reason: 'not_installed',
      },
    },
    ocr_available: false,
    external_ai_enabled: false,
    checks: { storage: true, classical_cv: true, cpu: true },
  },
}

describe('useHealthStatus', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('keeps liveness connected when readiness returns HTTP 503 not_ready', async () => {
    vi.mocked(getHealth).mockResolvedValue({
      status: 'healthy',
      service: 'document-scanner-api',
      version: '0.1.0',
    })
    vi.mocked(getReadiness).mockResolvedValue({
      httpStatus: 503,
      data: {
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
      },
    })

    const { result } = renderHook(() => useHealthStatus())

    await waitFor(() => {
      expect(result.current.livenessStatus).toBe('connected')
      expect(result.current.readinessStatus).toBe('not_ready')
    })

    expect(result.current.readiness?.httpStatus).toBe(503)
    expect(result.current.readinessError).toBeNull()
  })

  it('reports readiness error separately when getReadiness throws', async () => {
    vi.mocked(getHealth).mockResolvedValue({
      status: 'healthy',
      service: 'document-scanner-api',
      version: '0.1.0',
    })
    vi.mocked(getReadiness).mockRejectedValue(
      new ApiClientError({
        message: 'Busy',
        code: 'server_busy',
        status: 503,
      }),
    )

    const { result } = renderHook(() => useHealthStatus())

    await waitFor(() => {
      expect(result.current.livenessStatus).toBe('connected')
      expect(result.current.readinessStatus).toBe('error')
    })

    expect(result.current.readinessError?.title).toBe('Backend Busy')
  })

  it('aborts the latest active refresh() controller on unmount (HEALTH-01)', async () => {
    let latestSignal: AbortSignal | undefined
    vi.mocked(getHealth)
      .mockResolvedValueOnce({
        status: 'healthy',
        service: 'api',
        version: '0.1.0',
      })
      .mockImplementationOnce((signal) => {
        latestSignal = signal
        return new Promise(() => {})
      })
    vi.mocked(getReadiness)
      .mockResolvedValueOnce(READY_RESULT)
      .mockImplementationOnce(() => new Promise(() => {}))

    const { result, unmount } = renderHook(() => useHealthStatus())
    await waitFor(() => {
      expect(result.current.livenessStatus).toBe('connected')
    })

    act(() => {
      void result.current.refresh()
    })
    expect(latestSignal?.aborted).toBe(false)

    unmount()
    expect(latestSignal?.aborted).toBe(true)
  })

  it('prevents stale earlier refresh from overwriting newer result (HEALTH-01)', async () => {
    let resolveSlow!: (value: {
      status: string
      service: string
      version: string
    }) => void
    vi.mocked(getHealth)
      .mockResolvedValueOnce({ status: 'healthy', service: 'api', version: '1.0' })
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveSlow = resolve
          }),
      )
      .mockResolvedValueOnce({ status: 'healthy', service: 'api', version: '2.0' })
    vi.mocked(getReadiness).mockResolvedValue(READY_RESULT)

    const { result } = renderHook(() => useHealthStatus())
    await waitFor(() => {
      expect(result.current.health?.version).toBe('1.0')
    })

    act(() => {
      void result.current.refresh()
    })
    await act(async () => {
      await result.current.refresh()
    })
    expect(result.current.health?.version).toBe('2.0')

    await act(async () => {
      resolveSlow({ status: 'healthy', service: 'api', version: 'stale' })
      await Promise.resolve()
    })
    expect(result.current.health?.version).toBe('2.0')
  })

  it('reports liveness failure independently from readiness success (HEALTH-01)', async () => {
    vi.mocked(getHealth).mockRejectedValue(
      new ApiClientError({
        message: 'Down',
        code: 'network_error',
        isNetworkError: true,
      }),
    )
    vi.mocked(getReadiness).mockResolvedValue(READY_RESULT)

    const { result } = renderHook(() => useHealthStatus())

    await waitFor(() => {
      expect(result.current.livenessStatus).toBe('unavailable')
      expect(result.current.readinessStatus).toBe('ready')
    })
  })
})
