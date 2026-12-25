import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { NotificationProvider } from '../contexts/NotificationContext'
import { SessionProvider } from '../contexts/SessionContext'
import {
  ApiClientError,
  createSession,
  deleteImage,
  uploadImage,
} from '../services/api'
import { useDocumentUpload } from './useDocumentUpload'

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    createSession: vi.fn(),
    uploadImage: vi.fn(),
    deleteImage: vi.fn(),
  }
})

function wrapper({ children }: { children: ReactNode }) {
  return (
    <NotificationProvider>
      <SessionProvider>{children}</SessionProvider>
    </NotificationProvider>
  )
}

function makeFile(name: string, type = 'image/png', size = 1024): File {
  const file = new File([new Uint8Array([1, 2, 3])], name, { type })
  Object.defineProperty(file, 'size', { value: size })
  return file
}

describe('useDocumentUpload', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(createSession).mockResolvedValue({
      session_id: 'sid-1',
      created_at: '2026-12-25T00:00:00Z',
      expires_at: '2026-12-25T00:30:00Z',
    })
  })

  it('uploads a valid image and revokes object URL on removal', async () => {
    const createUrl = vi.fn().mockReturnValue('blob:mock-1')
    const revokeUrl = vi.fn()
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: createUrl,
      revokeObjectURL: revokeUrl,
    })

    vi.mocked(uploadImage).mockResolvedValueOnce({
      image_id: 'img-1',
      width: 800,
      height: 1000,
      format: 'PNG',
      preview_url: '/api/v1/sessions/sid-1/images/img-1',
    })
    vi.mocked(deleteImage).mockResolvedValueOnce({
      image_id: 'img-1',
      deleted: true,
    })

    const { result } = renderHook(() => useDocumentUpload(), { wrapper })

    await act(async () => {
      const ok = await result.current.upload(makeFile('page1.png'))
      expect(ok).toBe(true)
    })
    expect(result.current.activeImage?.imageId).toBe('img-1')
    expect(result.current.activeImage?.sizeBytes).toBe(1024)

    await act(async () => {
      const removed = await result.current.remove()
      expect(removed).toBe(true)
    })
    expect(result.current.activeImage).toBeNull()
    expect(revokeUrl).toHaveBeenCalledWith('blob:mock-1')
  })

  it('preserves previous image on failed replacement and keeps new image if old cleanup fails', async () => {
    vi.mocked(uploadImage)
      .mockResolvedValueOnce({
        image_id: 'img-1',
        width: 800,
        height: 1000,
        format: 'PNG',
        preview_url: '/api/v1/sessions/sid-1/images/img-1',
      })
      .mockRejectedValueOnce(
        new ApiClientError({
          message: 'Server failed',
          code: 'internal_error',
          status: 500,
        }),
      )
      .mockResolvedValueOnce({
        image_id: 'img-2',
        width: 900,
        height: 1200,
        format: 'PNG',
        preview_url: '/api/v1/sessions/sid-1/images/img-2',
      })
    vi.mocked(deleteImage).mockRejectedValueOnce(
      new ApiClientError({
        message: 'Cleanup failed',
        code: 'network_error',
        isNetworkError: true,
      }),
    )

    const { result } = renderHook(() => useDocumentUpload(), { wrapper })

    await act(async () => {
      await result.current.upload(makeFile('first.png'))
    })
    expect(result.current.activeImage?.imageId).toBe('img-1')

    await act(async () => {
      const ok = await result.current.replace(makeFile('second-fail.png'))
      expect(ok).toBe(false)
    })
    expect(result.current.activeImage?.imageId).toBe('img-1')
    expect(result.current.error?.title).toBe('Unexpected Server Error')

    await act(async () => {
      const ok = await result.current.replace(makeFile('second-ok.png'))
      expect(ok).toBe(true)
    })
    expect(result.current.activeImage?.imageId).toBe('img-2')
  })

  it('suppresses caller cancellation without setting error and keeps previous image', async () => {
    let rejectSecond!: (reason: unknown) => void
    vi.mocked(uploadImage)
      .mockResolvedValueOnce({
        image_id: 'img-1',
        width: 800,
        height: 1000,
        format: 'PNG',
        preview_url: '/api/v1/sessions/sid-1/images/img-1',
      })
      .mockImplementationOnce(
        (_sid, _file, signal) =>
          new Promise((_resolve, reject) => {
            rejectSecond = reject
            signal?.addEventListener('abort', () => {
              reject(
                new ApiClientError({
                  message: 'Cancelled',
                  code: 'request_aborted',
                  isAborted: true,
                  isTimeout: false,
                }),
              )
            })
          }),
      )

    const { result } = renderHook(() => useDocumentUpload(), { wrapper })

    await act(async () => {
      await result.current.upload(makeFile('first.png'))
    })

    let replacePromise!: Promise<boolean>
    await act(async () => {
      replacePromise = result.current.replace(makeFile('second.png'))
      await Promise.resolve()
    })

    act(() => {
      result.current.cancel()
    })
    expect(rejectSecond).toBeDefined()
    expect(await replacePromise).toBe(false)
    expect(result.current.error).toBeNull()
    expect(result.current.activeImage?.imageId).toBe('img-1')
  })

  it('does not let delayed deletion of image A clear newer image B (success and 404, UPLOAD-02)', async () => {
    let resolveDeleteA!: (value: { image_id: string; deleted: boolean }) => void
    let rejectDeleteA!: (reason: unknown) => void

    vi.mocked(uploadImage)
      .mockResolvedValueOnce({
        image_id: 'img-a',
        width: 800,
        height: 1000,
        format: 'PNG',
        preview_url: '/api/v1/sessions/sid-1/images/img-a',
      })
      .mockResolvedValueOnce({
        image_id: 'img-b',
        width: 900,
        height: 1200,
        format: 'PNG',
        preview_url: '/api/v1/sessions/sid-1/images/img-b',
      })
      .mockResolvedValueOnce({
        image_id: 'img-c',
        width: 950,
        height: 1250,
        format: 'PNG',
        preview_url: '/api/v1/sessions/sid-1/images/img-c',
      })

    vi.mocked(deleteImage)
      .mockReturnValueOnce(
        new Promise((resolve) => {
          resolveDeleteA = resolve
        }),
      )
      .mockReturnValueOnce(
        new Promise((_resolve, reject) => {
          rejectDeleteA = reject
        }),
      )

    const { result } = renderHook(() => useDocumentUpload(), { wrapper })

    await act(async () => {
      await result.current.upload(makeFile('a.png'))
    })
    expect(result.current.activeImage?.imageId).toBe('img-a')

    // Start removing A, then upload B before delete A resolves.
    let removeAPromise!: Promise<boolean>
    act(() => {
      removeAPromise = result.current.remove()
    })
    await act(async () => {
      await result.current.upload(makeFile('b.png'))
    })
    expect(result.current.activeImage?.imageId).toBe('img-b')

    await act(async () => {
      resolveDeleteA({ image_id: 'img-a', deleted: true })
      expect(await removeAPromise).toBe(false)
    })
    expect(result.current.activeImage?.imageId).toBe('img-b')

    // Repeat with delayed 404 delete of B while uploading C.
    let removeBPromise!: Promise<boolean>
    act(() => {
      removeBPromise = result.current.remove()
    })
    await act(async () => {
      await result.current.upload(makeFile('c.png'))
    })
    expect(result.current.activeImage?.imageId).toBe('img-c')

    await act(async () => {
      rejectDeleteA(
        new ApiClientError({
          message: 'Not found',
          code: 'image_not_found',
          status: 404,
        }),
      )
      expect(await removeBPromise).toBe(false)
    })
    expect(result.current.activeImage?.imageId).toBe('img-c')
  })

  it('ignores obsolete preview errors and preserves current object URL on cancelled replacement (UPLOAD-02, UPLOAD-03)', async () => {
    let counter = 0
    const createUrl = vi.fn(() => `blob:mock-${++counter}`)
    const revokeUrl = vi.fn()
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: createUrl,
      revokeObjectURL: revokeUrl,
    })

    vi.mocked(uploadImage)
      .mockResolvedValueOnce({
        image_id: 'img-1',
        width: 800,
        height: 1000,
        format: 'PNG',
        preview_url: '/api/v1/sessions/sid-1/images/img-1',
      })
      .mockImplementationOnce(
        (_sid, _file, signal) =>
          new Promise((_resolve, reject) => {
            signal?.addEventListener('abort', () => {
              reject(
                new ApiClientError({
                  message: 'Cancelled',
                  code: 'request_aborted',
                  isAborted: true,
                  isTimeout: false,
                }),
              )
            })
          }),
      )

    const { result } = renderHook(() => useDocumentUpload(), { wrapper })

    await act(async () => {
      await result.current.upload(makeFile('first.png'))
    })
    expect(result.current.localPreviewUrl).toBe('blob:mock-1')

    let pendingReplace!: Promise<boolean>
    await act(async () => {
      pendingReplace = result.current.replace(makeFile('second.png'))
      await Promise.resolve()
    })
    act(() => {
      result.current.cancel()
    })
    await pendingReplace

    // Must revoke blob:mock-2 (aborted upload), NOT blob:mock-1 (active image).
    expect(revokeUrl).toHaveBeenCalledWith('blob:mock-2')
    expect(revokeUrl).not.toHaveBeenCalledWith('blob:mock-1')

    // Obsolete image preview error must be ignored.
    act(() => {
      result.current.handlePreviewLoadError('img-obsolete')
    })
    expect(result.current.error).toBeNull()

    // Active image preview error is still reported.
    act(() => {
      result.current.handlePreviewLoadError('img-1')
    })
    expect(result.current.error?.code).toBe('preview_load_failed')
  })
})
