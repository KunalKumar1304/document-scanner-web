import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiClientError, createSession, deleteSession } from '../services/api'
import { SessionProvider, useSession } from './SessionContext'

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    createSession: vi.fn(),
    deleteSession: vi.fn(),
  }
})

function wrapper({ children }: { children: ReactNode }) {
  return <SessionProvider>{children}</SessionProvider>
}

describe('SessionContext', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('shares a single in-flight POST /sessions across concurrent ensureSession() calls (C-04)', async () => {
    let resolveCreate!: (value: {
      session_id: string
      created_at: string
      expires_at: string
    }) => void
    vi.mocked(createSession).mockReturnValueOnce(
      new Promise((resolve) => {
        resolveCreate = resolve
      }),
    )

    const { result } = renderHook(() => useSession(), { wrapper })

    let promises!: [Promise<string>, Promise<string>, Promise<string>]
    act(() => {
      promises = [
        result.current.ensureSession(),
        result.current.ensureSession(),
        result.current.ensureSession(),
      ]
    })

    expect(createSession).toHaveBeenCalledTimes(1)
    expect(result.current.status).toBe('creating')

    await act(async () => {
      resolveCreate({
        session_id: '11111111-1111-4111-8111-111111111111',
        created_at: '2026-12-25T00:00:00Z',
        expires_at: '2026-12-25T00:30:00Z',
      })
      const ids = await Promise.all(promises)
      expect(ids).toEqual([
        '11111111-1111-4111-8111-111111111111',
        '11111111-1111-4111-8111-111111111111',
        '11111111-1111-4111-8111-111111111111',
      ])
    })

    // Subsequent call reuses active session without another POST.
    const reused = await result.current.ensureSession()
    expect(reused).toBe('11111111-1111-4111-8111-111111111111')
    expect(createSession).toHaveBeenCalledTimes(1)
  })

  it('propagates failure to all concurrent waiters and clears in-flight ref for retry', async () => {
    let rejectCreate!: (reason: unknown) => void
    vi.mocked(createSession)
      .mockReturnValueOnce(
        new Promise((_resolve, reject) => {
          rejectCreate = reject
        }),
      )
      .mockResolvedValueOnce({
        session_id: '22222222-2222-4222-8222-222222222222',
        created_at: '2026-12-25T00:00:00Z',
        expires_at: '2026-12-25T00:30:00Z',
      })

    const { result } = renderHook(() => useSession(), { wrapper })

    let p1!: Promise<string>
    let p2!: Promise<string>
    act(() => {
      p1 = result.current.ensureSession()
      p2 = result.current.ensureSession()
    })
    expect(createSession).toHaveBeenCalledTimes(1)

    await act(async () => {
      rejectCreate(
        new ApiClientError({
          message: 'Capacity full',
          code: 'session_capacity_exceeded',
          status: 429,
        }),
      )
      await expect(p1).rejects.toMatchObject({ status: 429 })
      await expect(p2).rejects.toMatchObject({ status: 429 })
    })

    expect(result.current.status).toBe('error')

    let retryId = ''
    await act(async () => {
      retryId = await result.current.ensureSession()
    })
    expect(retryId).toBe('22222222-2222-4222-8222-222222222222')
    expect(createSession).toHaveBeenCalledTimes(2)
  })

  it('keeps sessionId on 409 session_cleanup_pending during closeSession()', async () => {
    vi.mocked(createSession).mockResolvedValueOnce({
      session_id: '33333333-3333-4333-8333-333333333333',
      created_at: '2026-12-25T00:00:00Z',
      expires_at: '2026-12-25T00:30:00Z',
    })
    vi.mocked(deleteSession).mockRejectedValueOnce(
      new ApiClientError({
        message: 'Cleanup pending',
        code: 'session_cleanup_pending',
        status: 409,
      }),
    )

    const { result } = renderHook(() => useSession(), { wrapper })

    await act(async () => {
      await result.current.ensureSession()
    })

    let closed = true
    await act(async () => {
      closed = await result.current.closeSession()
    })

    expect(closed).toBe(false)
    expect(result.current.sessionId).toBe('33333333-3333-4333-8333-333333333333')
    expect(result.current.status).toBe('closing')
  })

  it('rejects obsolete session creation after resetSession() and allows fresh creation (SESSION-01)', async () => {
    let resolveFirst!: (value: {
      session_id: string
      created_at: string
      expires_at: string
    }) => void
    vi.mocked(createSession)
      .mockReturnValueOnce(
        new Promise((resolve) => {
          resolveFirst = resolve
        }),
      )
      .mockResolvedValueOnce({
        session_id: '44444444-4444-4444-8444-444444444444',
        created_at: '2026-12-25T00:01:00Z',
        expires_at: '2026-12-25T00:31:00Z',
      })

    const { result } = renderHook(() => useSession(), { wrapper })

    let firstPromise!: Promise<string>
    act(() => {
      firstPromise = result.current.ensureSession()
    })

    await act(async () => {
      await result.current.resetSession()
    })

    await act(async () => {
      resolveFirst({
        session_id: 'stale-session-id',
        created_at: '2026-12-25T00:00:00Z',
        expires_at: '2026-12-25T00:30:00Z',
      })
      await expect(firstPromise).rejects.toMatchObject({
        code: 'session_invalidated',
        isAborted: true,
      })
    })

    expect(result.current.sessionId).toBeNull()
    expect(result.current.status).toBe('idle')

    let freshId = ''
    await act(async () => {
      freshId = await result.current.ensureSession()
    })
    expect(freshId).toBe('44444444-4444-4444-8444-444444444444')
    expect(result.current.status).toBe('active')
  })

  it('rejects obsolete session creation after markSessionExpired() (SESSION-01)', async () => {
    let resolveFirst!: (value: {
      session_id: string
      created_at: string
      expires_at: string
    }) => void
    vi.mocked(createSession)
      .mockReturnValueOnce(
        new Promise((resolve) => {
          resolveFirst = resolve
        }),
      )
      .mockResolvedValueOnce({
        session_id: '55555555-5555-4555-8555-555555555555',
        created_at: '2026-12-25T00:01:00Z',
        expires_at: '2026-12-25T00:31:00Z',
      })

    const { result } = renderHook(() => useSession(), { wrapper })

    let firstPromise!: Promise<string>
    act(() => {
      firstPromise = result.current.ensureSession()
    })

    act(() => {
      result.current.markSessionExpired()
    })

    await act(async () => {
      resolveFirst({
        session_id: 'expired-stale-id',
        created_at: '2026-12-25T00:00:00Z',
        expires_at: '2026-12-25T00:30:00Z',
      })
      await expect(firstPromise).rejects.toMatchObject({
        code: 'session_invalidated',
        isAborted: true,
      })
    })

    expect(result.current.sessionId).toBeNull()
    expect(result.current.status).toBe('expired')

    let nextId = ''
    await act(async () => {
      nextId = await result.current.ensureSession()
    })
    expect(nextId).toBe('55555555-5555-4555-8555-555555555555')
  })

  it('invalidates pending session creation when closeSession() runs with no active ID (SESSION-02)', async () => {
    let resolveFirst!: (value: {
      session_id: string
      created_at: string
      expires_at: string
    }) => void
    vi.mocked(createSession)
      .mockReturnValueOnce(
        new Promise((resolve) => {
          resolveFirst = resolve
        }),
      )
      .mockResolvedValueOnce({
        session_id: '66666666-6666-4666-8666-666666666666',
        created_at: '2026-12-25T00:02:00Z',
        expires_at: '2026-12-25T00:32:00Z',
      })

    const { result } = renderHook(() => useSession(), { wrapper })

    let pendingCreate!: Promise<string>
    act(() => {
      pendingCreate = result.current.ensureSession()
    })

    let closeOk = false
    await act(async () => {
      closeOk = await result.current.closeSession()
    })
    expect(closeOk).toBe(true)

    await act(async () => {
      resolveFirst({
        session_id: 'closed-stale-id',
        created_at: '2026-12-25T00:00:00Z',
        expires_at: '2026-12-25T00:30:00Z',
      })
      await expect(pendingCreate).rejects.toMatchObject({
        code: 'session_invalidated',
        isAborted: true,
      })
    })

    expect(result.current.sessionId).toBeNull()
    expect(result.current.status).toBe('idle')

    let freshId = ''
    await act(async () => {
      freshId = await result.current.ensureSession()
    })
    expect(freshId).toBe('66666666-6666-4666-8666-666666666666')
  })

  it('clears active session cleanly when deleteSession returns 404 (SESSION-02)', async () => {
    vi.mocked(createSession).mockResolvedValueOnce({
      session_id: '77777777-7777-4777-8777-777777777777',
      created_at: '2026-12-25T00:00:00Z',
      expires_at: '2026-12-25T00:30:00Z',
    })
    vi.mocked(deleteSession).mockRejectedValueOnce(
      new ApiClientError({
        message: 'Not found',
        code: 'session_not_found',
        status: 404,
      }),
    )

    const { result } = renderHook(() => useSession(), { wrapper })
    await act(async () => {
      await result.current.ensureSession()
    })
    let closed = false
    await act(async () => {
      closed = await result.current.closeSession()
    })
    expect(closed).toBe(true)
    expect(result.current.sessionId).toBeNull()
    expect(result.current.status).toBe('idle')
  })
})
