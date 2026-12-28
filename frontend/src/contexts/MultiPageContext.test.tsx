import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiClientError, parseRetryAfterSeconds } from '../services/api'
import type { BatchStatusResponse, BatchUploadResponse } from '../types/api'
import { mapApiErrorToUserMessage } from '../utils/errorMessages'
import { MultiPageProvider, useMultiPage } from './MultiPageContext'
import { NotificationProvider } from './NotificationContext'
import { SessionProvider, useSession } from './SessionContext'

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    createSession: vi.fn(),
    deleteSession: vi.fn(),
    uploadImagesBatch: vi.fn(),
    createBatch: vi.fn(),
    getBatchStatus: vi.fn(),
    cancelBatch: vi.fn(),
    retryBatch: vi.fn(),
    listBatches: vi.fn(),
    getPages: vi.fn(),
    updatePages: vi.fn(),
  }
})

import {
  cancelBatch,
  createBatch,
  createSession,
  deleteSession,
  getBatchStatus,
  getPages,
  listBatches,
  retryBatch,
  updatePages,
  uploadImagesBatch,
} from '../services/api'
import type { PageResponse } from '../types/api'

function makeBatchStatus(
  batchId: string,
  status: BatchStatusResponse['status'],
  completedCount = 0,
  failedCount = 0,
  totalItems = 2,
): BatchStatusResponse {
  const remaining = Math.max(0, totalItems - completedCount - failedCount)
  return {
    batch_id: batchId,
    job_id: 'job-1',
    status,
    is_provisional: true,
    preset_name: 'Default',
    retried_from_batch_id: null,
    add_to_pages: true,
    progress: {
      total_items: totalItems,
      queued_count: status === 'queued' ? remaining : 0,
      processing_count: status === 'processing' ? remaining : 0,
      completed_count: completedCount,
      needs_review_count: 0,
      failed_count: failedCount,
      cancelled_count: status === 'cancelled' ? remaining : 0,
      percent: totalItems > 0 ? ((completedCount + failedCount) / totalItems) * 100 : 0,
      retry_eligible_count: failedCount + (status === 'cancelled' ? remaining : 0),
    },
    items: [
      {
        image_id: 'img-1',
        order_index: 0,
        status: completedCount > 0 ? 'completed' : status === 'queued' ? 'queued' : 'processing',
        auto_detected: completedCount > 0 ? true : null,
        confidence: completedCount > 0 ? 0.92 : null,
        is_clipped: false,
        needs_manual_review: false,
        is_provisional: true,
        error_code: null,
        error_message: null,
        timings_ms: null,
        started_at: null,
        finished_at: null,
      },
      {
        image_id: 'img-2',
        order_index: 1,
        status: failedCount > 0 ? 'failed' : status === 'queued' ? 'queued' : 'processing',
        auto_detected: null,
        confidence: null,
        is_clipped: false,
        needs_manual_review: false,
        is_provisional: true,
        error_code: failedCount > 0 ? 'singular_homography' : null,
        error_message: failedCount > 0 ? 'Could not rectify.' : null,
        timings_ms: null,
        started_at: null,
        finished_at: null,
      },
    ],
    created_at: '2026-12-27T10:00:00Z',
    updated_at: '2026-12-27T10:00:01Z',
  }
}

function makeWrapper() {
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <NotificationProvider>
        <SessionProvider>
          <MultiPageProvider>{children}</MultiPageProvider>
        </SessionProvider>
      </NotificationProvider>
    )
  }
}

function useCombined() {
  return {
    session: useSession(),
    mp: useMultiPage(),
  }
}

describe('MultiPageContext', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.resetAllMocks()
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => 'visible',
    })
    vi.mocked(createSession).mockResolvedValue({
      session_id: 'sess-1',
      created_at: '2026-12-27T10:00:00Z',
      expires_at: '2026-12-27T11:00:00Z',
    })
    vi.mocked(deleteSession).mockResolvedValue({
      session_id: 'sess-1',
      deleted: true,
      files_removed: 0,
    })
    vi.mocked(getPages).mockResolvedValue({
      pages: [],
      total_pages: 0,
      max_pages: 100,
    })
    vi.mocked(listBatches).mockResolvedValue({
      batches: [],
      total_batches: 0,
    })
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('aborts active uploads and ignores stale responses on session reset', async () => {
    let resolveUpload: ((v: BatchUploadResponse) => void) | null = null
    let capturedSignal: AbortSignal | undefined
    vi.mocked(uploadImagesBatch).mockImplementation((_sid, _files, signal) => {
      capturedSignal = signal
      return new Promise<BatchUploadResponse>((resolve) => {
        resolveUpload = resolve
      })
    })

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    const file = new File(['abc'], 'doc.png', { type: 'image/png' })
    let uploadPromise!: Promise<void>
    await act(async () => {
      uploadPromise = result.current.mp.uploadFiles([file])
      await Promise.resolve()
      await Promise.resolve()
    })

    expect(capturedSignal).toBeDefined()
    expect(capturedSignal?.aborted).toBe(false)
    expect(result.current.mp.uploadQueue).toHaveLength(1)

    await act(async () => {
      await result.current.session.resetSession()
    })

    expect(capturedSignal?.aborted).toBe(true)
    expect(result.current.mp.uploadQueue).toHaveLength(0)

    // Delayed response from obsolete epoch MUST NOT repopulate queue.
    await act(async () => {
      resolveUpload?.({
        total: 1,
        succeeded_count: 1,
        failed_count: 0,
        results: [
          {
            index: 0,
            status: 'succeeded',
            image: {
              image_id: 'stale-img',
              width: 100,
              height: 100,
              format: 'PNG',
              preview_url: '/api/v1/sessions/sess-1/images/stale-img',
            },
            error: null,
          },
        ],
      })
      await uploadPromise
    })

    expect(result.current.mp.uploadQueue).toHaveLength(0)
    expect(result.current.mp.batches).toHaveLength(0)
  })

  it('polls adaptively (1s active, 2s stalled/queued), honors 429 Retry-After, pauses hidden, and stops on terminal', async () => {
    vi.mocked(createBatch).mockResolvedValue({
      batch_id: 'batch-1',
      job_id: 'job-1',
      status: 'processing',
      total_items: 2,
      retried_from_batch_id: null,
      created_at: '2026-12-27T10:00:00Z',
    })

    const proc0 = makeBatchStatus('batch-1', 'processing', 0, 0)
    const proc1 = makeBatchStatus('batch-1', 'processing', 1, 0)
    const queued = makeBatchStatus('batch-1', 'queued', 0, 0)
    const done = makeBatchStatus('batch-1', 'completed_with_errors', 1, 1)

    vi.mocked(getBatchStatus)
      .mockResolvedValueOnce(proc0) // initial snapshot on submit
      .mockResolvedValueOnce(proc1) // 1s tick -> progress changed -> stays 1s
      .mockResolvedValueOnce(queued) // 1s tick -> queued -> slows to 2s
      .mockRejectedValueOnce(
        new ApiClientError({
          message: 'rate limited',
          code: 'rate_limited',
          status: 429,
          retryAfterSeconds: 6,
        }),
      ) // 2s tick -> backoff 6s
      .mockRejectedValueOnce(
        new ApiClientError({
          message: 'rate limited again',
          code: 'rate_limited',
          status: 429,
          retryAfterSeconds: 45, // clamped to 15s max!
        }),
      )
      .mockResolvedValueOnce(done) // terminal -> stop polling

    const { result, unmount } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await result.current.mp.submitBatch({ imageIds: ['img-1', 'img-2'] })
    })
    expect(result.current.mp.pollingState).toBe('polling')
    expect(result.current.mp.pollingIntervalMs).toBe(1000)

    // Tick 1: 1000ms -> proc1 -> still 1000ms
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(result.current.mp.activeBatch?.progress.completed_count).toBe(1)
    expect(result.current.mp.pollingIntervalMs).toBe(1000)

    // Tick 2: 1000ms -> queued -> slows to 2000ms
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(result.current.mp.pollingIntervalMs).toBe(2000)

    // Tick 3: 2000ms -> 429 Retry-After: 6 -> backoff 6000ms
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect(result.current.mp.pollingState).toBe('backoff')
    expect(result.current.mp.pollingBackoffSeconds).toBe(6)
    expect(result.current.mp.pollingIntervalMs).toBe(6000)

    // Tick 4: 6000ms -> 429 Retry-After: 45 -> capped at 15000ms!
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000)
    })
    expect(result.current.mp.pollingBackoffSeconds).toBe(15)
    expect(result.current.mp.pollingIntervalMs).toBe(15000)

    // Hide tab -> pauses immediately and does not fire timers
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => 'hidden',
    })
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    expect(result.current.mp.pollingState).toBe('paused_hidden')

    const callsWhileHidden = vi.mocked(getBatchStatus).mock.calls.length
    await act(async () => {
      await vi.advanceTimersByTimeAsync(20000)
    })
    expect(vi.mocked(getBatchStatus).mock.calls.length).toBe(callsWhileHidden)

    // Show tab again -> resumes and receives terminal snapshot -> stops polling
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => 'visible',
    })
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(result.current.mp.activeBatch?.status).toBe('completed_with_errors')
    expect(result.current.mp.pollingState).toBe('stopped')
    // 1 initial session hydration (M1) + 1 refresh after terminal batch with add_to_pages.
    expect(getPages).toHaveBeenCalledTimes(2)

    const callsAfterTerminal = vi.mocked(getBatchStatus).mock.calls.length
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15000)
    })
    expect(vi.mocked(getBatchStatus).mock.calls.length).toBe(callsAfterTerminal)
    unmount()
  })

  it('backs off to 2000ms after 10s without progress and handles 404 batch_not_found & session expiry', async () => {
    vi.mocked(createBatch).mockResolvedValue({
      batch_id: 'batch-stall',
      job_id: 'job-s',
      status: 'processing',
      total_items: 2,
      retried_from_batch_id: null,
      created_at: '2026-12-27T10:00:00Z',
    })
    const unchanged = makeBatchStatus('batch-stall', 'processing', 0, 0)
    vi.mocked(getBatchStatus)
      .mockResolvedValueOnce(unchanged)
      .mockResolvedValueOnce(unchanged)
      .mockRejectedValueOnce(
        new ApiClientError({
          message: 'missing',
          code: 'batch_not_found',
          status: 404,
        }),
      )

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await result.current.mp.submitBatch({ imageIds: ['img-1', 'img-2'] })
    })

    // Advance clock > 10s so progress appears stalled on next response.
    vi.setSystemTime(Date.now() + 11_000)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(result.current.mp.pollingIntervalMs).toBe(2000)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect(result.current.mp.lastPollError?.code).toBe('batch_not_found')
    expect(result.current.mp.batches).toHaveLength(0)
    expect(result.current.mp.pollingState).toBe('stopped')
  })

  it('cancels, retries failed batches, and exposes parsed Retry-After & Stage 4 error messages', async () => {
    vi.mocked(createBatch).mockResolvedValue({
      batch_id: 'b-1',
      job_id: 'j-1',
      status: 'processing',
      total_items: 2,
      retried_from_batch_id: null,
      created_at: '2026-12-27T10:00:00Z',
    })
    vi.mocked(cancelBatch).mockResolvedValue({
      batch_id: 'b-1',
      status: 'cancelled',
    })
    vi.mocked(retryBatch).mockResolvedValue({
      batch_id: 'b-2',
      job_id: 'j-2',
      status: 'queued',
      total_items: 1,
      retried_from_batch_id: 'b-1',
      created_at: '2026-12-27T10:00:05Z',
    })
    vi.mocked(getBatchStatus)
      .mockResolvedValueOnce(makeBatchStatus('b-1', 'processing', 0, 0))
      .mockResolvedValueOnce(makeBatchStatus('b-1', 'cancelled', 0, 0))
      .mockResolvedValueOnce(makeBatchStatus('b-2', 'completed', 1, 0, 1))

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await result.current.mp.submitBatch({ imageIds: ['img-1', 'img-2'] })
    })
    await act(async () => {
      const ok = await result.current.mp.cancelBatch('b-1')
      expect(ok).toBe(true)
    })
    expect(result.current.mp.activeBatch?.status).toBe('cancelled')

    await act(async () => {
      const retried = await result.current.mp.retryBatch('b-1', ['img-2'])
      expect(retried?.batch_id).toBe('b-2')
    })
    expect(result.current.mp.activeBatch?.batch_id).toBe('b-2')

    // Exponential backoff without Retry-After header + parseRetryAfterSeconds checks
    expect(parseRetryAfterSeconds('12')).toBe(12)
    expect(parseRetryAfterSeconds('invalid')).toBeNull()
    expect(
      mapApiErrorToUserMessage(
        new ApiClientError({
          message: 'cap',
          code: 'batch_capacity_exceeded',
          status: 429,
        }),
      ).title,
    ).toBe('Too Many Active Batches')
    expect(
      mapApiErrorToUserMessage(
        new ApiClientError({
          message: 'cam',
          code: 'camera_insecure_origin',
          status: null,
        }),
      ).title,
    ).toBe('Secure Context Required for Camera')
  })

  it('clears state and marks session expired on 404 session_expired during polling', async () => {
    vi.mocked(createBatch).mockResolvedValue({
      batch_id: 'b-exp',
      job_id: 'j-exp',
      status: 'processing',
      total_items: 2,
      retried_from_batch_id: null,
      created_at: '2026-12-27T10:00:00Z',
    })
    vi.mocked(getBatchStatus)
      .mockResolvedValueOnce(makeBatchStatus('b-exp', 'processing', 0, 0))
      .mockRejectedValueOnce(
        new ApiClientError({
          message: 'expired',
          code: 'session_expired',
          status: 404,
        }),
      )

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await result.current.mp.submitBatch({ imageIds: ['img-1', 'img-2'] })
    })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })

    expect(result.current.session.status).toBe('expired')
    expect(result.current.mp.batches).toHaveLength(0)
    expect(result.current.mp.uploadQueue).toHaveLength(0)
  })

  it('automatically hydrates existing pages and batches once on session activation and resumes polling', async () => {
    const restoredPage: PageResponse = {
      page_id: 'page-1',
      image_id: 'img-1',
      order_index: 0,
      rotation_deg: 0,
      width: 400,
      height: 300,
      warped_width: 400,
      warped_height: 300,
      has_warped: true,
      has_enhanced: false,
      auto_detected: true,
      auto_detected_corners: null,
      manual_corners: null,
      detection_confidence: 0.9,
      is_clipped: false,
      needs_manual_review: false,
      is_provisional: true,
      state_revision: 1,
      active_batch_id: null,
      thumbnail_url: '/api/v1/sessions/sess-1/images/img-1?variant=thumbnail&rot=0&rev=1',
      created_at: '2026-12-27T10:00:00Z',
      updated_at: '2026-12-27T10:00:00Z',
    }
    const activeRestored = makeBatchStatus('batch-restored', 'processing', 1, 0)
    vi.mocked(getPages).mockResolvedValueOnce({
      pages: [restoredPage],
      total_pages: 1,
      max_pages: 100,
    })
    vi.mocked(listBatches).mockResolvedValueOnce({
      batches: [activeRestored],
      total_batches: 1,
    })
    vi.mocked(getBatchStatus).mockResolvedValueOnce(
      makeBatchStatus('batch-restored', 'completed', 2, 0),
    )

    const { result, rerender } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await result.current.session.ensureSession()
    })
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })

    expect(getPages).toHaveBeenCalledTimes(1)
    expect(listBatches).toHaveBeenCalledTimes(1)
    expect(result.current.mp.pages).toEqual([restoredPage])
    expect(result.current.mp.batches).toEqual([activeRestored])
    expect(result.current.mp.activeBatch?.batch_id).toBe('batch-restored')
    expect(result.current.mp.pollingState).toBe('polling')

    // Re-rendering with the same active session must NOT re-trigger hydration.
    rerender()
    rerender()
    await act(async () => {
      await Promise.resolve()
    })
    expect(getPages).toHaveBeenCalledTimes(1)
    expect(listBatches).toHaveBeenCalledTimes(1)

    // Resumed polling completes cleanly.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(result.current.mp.activeBatch?.status).toBe('completed')
    expect(result.current.mp.pollingState).toBe('stopped')
  })

  it('hydrates an empty newly created session cleanly without errors', async () => {
    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await result.current.session.ensureSession()
    })
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })

    expect(getPages).toHaveBeenCalledTimes(1)
    expect(listBatches).toHaveBeenCalledTimes(1)
    expect(result.current.mp.pages).toEqual([])
    expect(result.current.mp.batches).toEqual([])
    expect(result.current.mp.error).toBeNull()
    expect(result.current.mp.pollingState).toBe('idle')
  })

  it('aborts in-flight hydration on session reset/expiry and ignores stale responses', async () => {
    let pagesSignal: AbortSignal | undefined
    let batchesSignal: AbortSignal | undefined
    let resolvePages: ((v: { pages: PageResponse[]; total_pages: number; max_pages: number }) => void) | null = null
    let resolveBatches: ((v: { batches: BatchStatusResponse[]; total_batches: number }) => void) | null = null

    vi.mocked(getPages).mockImplementationOnce((_sid, signal) => {
      pagesSignal = signal
      return new Promise((resolve) => {
        resolvePages = resolve
      })
    })
    vi.mocked(listBatches).mockImplementationOnce((_sid, signal) => {
      batchesSignal = signal
      return new Promise((resolve) => {
        resolveBatches = resolve
      })
    })

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await result.current.session.ensureSession()
    })
    expect(pagesSignal?.aborted).toBe(false)
    expect(batchesSignal?.aborted).toBe(false)

    await act(async () => {
      result.current.session.markSessionExpired()
    })
    expect(pagesSignal?.aborted).toBe(true)
    expect(batchesSignal?.aborted).toBe(true)

    // Delayed responses from obsolete epoch must not populate state.
    await act(async () => {
      resolvePages?.({
        pages: [
          {
            page_id: 'stale-page',
            image_id: 'stale-img',
            order_index: 0,
            rotation_deg: 0,
            width: 100,
            height: 100,
            warped_width: 100,
            warped_height: 100,
            has_warped: true,
            has_enhanced: false,
            auto_detected: true,
            auto_detected_corners: null,
            manual_corners: null,
            detection_confidence: 0.9,
            is_clipped: false,
            needs_manual_review: false,
            is_provisional: true,
            state_revision: 1,
            active_batch_id: null,
            thumbnail_url: '/thumb',
            created_at: '2026-12-27T10:00:00Z',
            updated_at: '2026-12-27T10:00:00Z',
          },
        ],
        total_pages: 1,
        max_pages: 100,
      })
      resolveBatches?.({
        batches: [makeBatchStatus('stale-batch', 'completed', 2, 0)],
        total_batches: 1,
      })
      await Promise.resolve()
      await Promise.resolve()
    })

    expect(result.current.mp.pages).toEqual([])
    expect(result.current.mp.batches).toEqual([])
  })

  it('restores original hydrated pages when the very first mutation rejects (S5-R08)', async () => {
    const hydratedPage1: PageResponse = {
      page_id: 'hyd-p1',
      image_id: 'hyd-img-1',
      order_index: 0,
      rotation_deg: 90,
      width: 600,
      height: 800,
      warped_width: 580,
      warped_height: 760,
      has_warped: true,
      has_enhanced: true,
      auto_detected: true,
      auto_detected_corners: [
        [10, 10],
        [590, 10],
        [590, 790],
        [10, 790],
      ],
      manual_corners: null,
      detection_confidence: 0.91,
      is_clipped: false,
      needs_manual_review: false,
      is_provisional: true,
      state_revision: 3,
      active_batch_id: null,
      thumbnail_url: '/api/v1/sessions/sess-1/images/hyd-img-1?variant=thumbnail&rot=90&rev=3',
      created_at: '2026-12-27T10:00:00Z',
      updated_at: '2026-12-27T10:01:00Z',
    }
    const hydratedPage2: PageResponse = {
      page_id: 'hyd-p2',
      image_id: 'hyd-img-2',
      order_index: 1,
      rotation_deg: 0,
      width: 1200,
      height: 900,
      warped_width: 1180,
      warped_height: 880,
      has_warped: true,
      has_enhanced: false,
      auto_detected: false,
      auto_detected_corners: null,
      manual_corners: [
        [20, 20],
        [1180, 20],
        [1180, 880],
        [20, 880],
      ],
      detection_confidence: 0.42,
      is_clipped: true,
      needs_manual_review: true,
      is_provisional: true,
      state_revision: 2,
      active_batch_id: null,
      thumbnail_url: '/api/v1/sessions/sess-1/images/hyd-img-2?variant=thumbnail&rot=0&rev=2',
      created_at: '2026-12-27T10:00:05Z',
      updated_at: '2026-12-27T10:01:05Z',
    }
    const hydratedPages = [hydratedPage1, hydratedPage2]

    let rejectFirstMutation: ((err: unknown) => void) | null = null
    vi.mocked(getPages).mockResolvedValueOnce({
      pages: hydratedPages,
      total_pages: 2,
      max_pages: 100,
    })
    vi.mocked(updatePages).mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          rejectFirstMutation = reject
        }),
    )

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    // 1. Hydrate a session containing two pages with no prior mutations.
    await act(async () => {
      await result.current.session.ensureSession()
    })
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })
    expect(getPages).toHaveBeenCalledTimes(1)
    expect(result.current.mp.pages).toEqual(hydratedPages)

    // 2. Immediately perform the very first page mutation (optimistically reordered).
    let mutationPromise!: Promise<boolean>
    await act(async () => {
      mutationPromise = result.current.mp.reorderPages(['hyd-p2', 'hyd-p1'])
      await Promise.resolve()
    })
    expect(updatePages).toHaveBeenCalledTimes(1)
    expect(result.current.mp.pages.map((p) => p.page_id)).toEqual([
      'hyd-p2',
      'hyd-p1',
    ])

    // 3. Reject the first mutation and verify rollback restores exact hydrated pages.
    await act(async () => {
      rejectFirstMutation?.(
        new ApiClientError({
          message: 'Page update rejected',
          code: 'image_processing',
          status: 409,
        }),
      )
      expect(await mutationPromise).toBe(false)
    })

    expect(result.current.mp.pages).toEqual(hydratedPages)
    expect(result.current.mp.pages.map((p) => p.order_index)).toEqual([0, 1])
    expect(result.current.mp.error?.code).toBe('image_processing')
  })

  it('handles hydration failure gracefully and prevents stale hydration from overwriting newer actions', async () => {
    vi.mocked(getPages).mockRejectedValueOnce(
      new ApiClientError({
        message: 'Temporary error',
        code: 'internal_error',
        status: 500,
      }),
    )
    vi.mocked(listBatches).mockResolvedValueOnce({
      batches: [makeBatchStatus('existing-b', 'completed', 2, 0)],
      total_batches: 1,
    })

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await result.current.session.ensureSession()
    })
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })

    expect(result.current.mp.error?.code).toBe('internal_error')
    expect(result.current.mp.pages).toEqual([])
    expect(result.current.mp.batches.map((b) => b.batch_id)).toEqual([
      'existing-b',
    ])

    // Session switch where a newer submitBatch completes before slow hydration returns.
    let resolveSlowBatches: ((v: { batches: BatchStatusResponse[]; total_batches: number }) => void) | null = null
    vi.mocked(createSession).mockResolvedValueOnce({
      session_id: 'sess-2',
      created_at: '2026-12-27T10:05:00Z',
      expires_at: '2026-12-27T11:05:00Z',
    })
    vi.mocked(getPages).mockResolvedValueOnce({
      pages: [],
      total_pages: 0,
      max_pages: 100,
    })
    vi.mocked(listBatches).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveSlowBatches = resolve
        }),
    )
    vi.mocked(createBatch).mockResolvedValueOnce({
      batch_id: 'newer-b',
      job_id: 'j-new',
      status: 'completed',
      total_items: 1,
      retried_from_batch_id: null,
      created_at: '2026-12-27T10:05:01Z',
    })
    vi.mocked(getBatchStatus).mockResolvedValueOnce(
      makeBatchStatus('newer-b', 'completed', 1, 0, 1),
    )

    await act(async () => {
      await result.current.session.resetSession()
    })
    await act(async () => {
      await result.current.session.ensureSession()
    })
    await act(async () => {
      await result.current.mp.submitBatch({ imageIds: ['img-1'] })
    })
    expect(result.current.mp.batches.map((b) => b.batch_id)).toEqual(['newer-b'])

    await act(async () => {
      resolveSlowBatches?.({ batches: [], total_batches: 0 })
      await Promise.resolve()
      await Promise.resolve()
    })
    expect(result.current.mp.batches.map((b) => b.batch_id)).toEqual(['newer-b'])
  })

  it('restores multiple non-contiguous removed pages in original order (M-S5-01)', async () => {
    const mkPage = (id: string, img: string, idx: number): PageResponse => ({
      page_id: id,
      image_id: img,
      order_index: idx,
      rotation_deg: 0,
      width: 400,
      height: 300,
      warped_width: 400,
      warped_height: 300,
      has_warped: true,
      has_enhanced: false,
      auto_detected: true,
      auto_detected_corners: null,
      manual_corners: null,
      detection_confidence: 0.9,
      is_clipped: false,
      needs_manual_review: false,
      is_provisional: true,
      state_revision: 1,
      active_batch_id: null,
      thumbnail_url: `/thumb/${img}`,
      created_at: '2026-12-27T10:00:00Z',
      updated_at: '2026-12-27T10:00:00Z',
    })
    const pA = mkPage('pA', 'iA', 0)
    const pB = mkPage('pB', 'iB', 1)
    const pC = mkPage('pC', 'iC', 2)
    const pD = mkPage('pD', 'iD', 3)
    const pE = mkPage('pE', 'iE', 4)

    vi.mocked(getPages).mockResolvedValueOnce({
      pages: [pA, pB, pC, pD, pE],
      total_pages: 5,
      max_pages: 100,
    })
    vi.mocked(updatePages)
      .mockResolvedValueOnce({
        pages: [pA, { ...pC, order_index: 1 }, { ...pE, order_index: 2 }],
        total_pages: 3,
      })
      .mockResolvedValueOnce({
        pages: [pA, pB, { ...pC, order_index: 2 }, { ...pE, order_index: 3 }],
        total_pages: 4,
      })
      .mockResolvedValueOnce({
        pages: [pA, pB, pC, pD, pE],
        total_pages: 5,
      })

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await result.current.session.ensureSession()
    })
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })

    await act(async () => {
      expect(await result.current.mp.removePages(['pD', 'pB'])).toBe(true)
    })
    expect(result.current.mp.pages.map((p) => p.image_id)).toEqual([
      'iA',
      'iC',
      'iE',
    ])

    await act(async () => {
      expect(await result.current.mp.undoRemovePages()).toBe(true)
    })
    expect(result.current.mp.pages.map((p) => p.image_id)).toEqual([
      'iA',
      'iB',
      'iC',
      'iD',
      'iE',
    ])
    expect(result.current.mp.lastRemovedPages).toBeNull()
    expect(vi.mocked(updatePages).mock.calls[1][1]).toEqual({
      action: 'add',
      image_ids: ['iB'],
      insert_index: 1,
    })
    expect(vi.mocked(updatePages).mock.calls[2][1]).toEqual({
      action: 'add',
      image_ids: ['iD'],
      insert_index: 3,
    })
  })

  it('keeps partial undo progress and retries only unrestored pages without duplicates (M-S5-01)', async () => {
    const mkPage = (id: string, img: string, idx: number): PageResponse => ({
      page_id: id,
      image_id: img,
      order_index: idx,
      rotation_deg: 0,
      width: 400,
      height: 300,
      warped_width: 400,
      warped_height: 300,
      has_warped: true,
      has_enhanced: false,
      auto_detected: true,
      auto_detected_corners: null,
      manual_corners: null,
      detection_confidence: 0.9,
      is_clipped: false,
      needs_manual_review: false,
      is_provisional: true,
      state_revision: 1,
      active_batch_id: null,
      thumbnail_url: `/thumb/${img}`,
      created_at: '2026-12-27T10:00:00Z',
      updated_at: '2026-12-27T10:00:00Z',
    })
    const pA = mkPage('pA', 'iA', 0)
    const pB = mkPage('pB', 'iB', 1)
    const pC = mkPage('pC', 'iC', 2)
    const pD = mkPage('pD', 'iD', 3)

    vi.mocked(getPages).mockResolvedValueOnce({
      pages: [pA, pB, pC, pD],
      total_pages: 4,
      max_pages: 100,
    })
    vi.mocked(updatePages)
      // Remove pB and pD
      .mockResolvedValueOnce({
        pages: [pA, { ...pC, order_index: 1 }],
        total_pages: 2,
      })
      // First undo attempt: pB succeeds, pD fails
      .mockResolvedValueOnce({
        pages: [pA, pB, { ...pC, order_index: 2 }],
        total_pages: 3,
      })
      .mockRejectedValueOnce(
        new ApiClientError({
          message: 'transient error',
          code: 'internal_error',
          status: 500,
        }),
      )
      // Retry undo: ONLY pD is sent and succeeds
      .mockResolvedValueOnce({
        pages: [pA, pB, pC, pD],
        total_pages: 4,
      })

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await result.current.session.ensureSession()
    })
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })

    await act(async () => {
      await result.current.mp.removePages(['pB', 'pD'])
    })

    await act(async () => {
      expect(await result.current.mp.undoRemovePages()).toBe(false)
    })
    // Client state accurately reflects pB already restored on server!
    expect(result.current.mp.pages.map((p) => p.image_id)).toEqual([
      'iA',
      'iB',
      'iC',
    ])
    expect(
      result.current.mp.lastRemovedPages?.restoreEntries.map((e) => e.imageId),
    ).toEqual(['iD'])
    expect(result.current.mp.error?.code).toBe('internal_error')

    await act(async () => {
      expect(await result.current.mp.undoRemovePages()).toBe(true)
    })
    expect(result.current.mp.pages.map((p) => p.image_id)).toEqual([
      'iA',
      'iB',
      'iC',
      'iD',
    ])
    expect(result.current.mp.lastRemovedPages).toBeNull()
    expect(updatePages).toHaveBeenCalledTimes(4)
    expect(vi.mocked(updatePages).mock.calls[3][1]).toEqual({
      action: 'add',
      image_ids: ['iD'],
      insert_index: 3,
    })
  })

  it('handles normal addUploadedImagesToPages, ignores late superseded response, and aborts on session change (S5-R01)', async () => {
    const mkPage = (id: string, img: string, idx: number): PageResponse => ({
      page_id: id,
      image_id: img,
      order_index: idx,
      rotation_deg: 0,
      width: 400,
      height: 300,
      warped_width: 400,
      warped_height: 300,
      has_warped: true,
      has_enhanced: false,
      auto_detected: true,
      auto_detected_corners: null,
      manual_corners: null,
      detection_confidence: 0.9,
      is_clipped: false,
      needs_manual_review: false,
      is_provisional: true,
      state_revision: 1,
      active_batch_id: null,
      thumbnail_url: `/thumb/${img}`,
      created_at: '2026-12-27T10:00:00Z',
      updated_at: '2026-12-27T10:00:00Z',
    })
    const pA = mkPage('pA', 'iA', 0)
    const pB = mkPage('pB', 'iB', 1)
    const pC = mkPage('pC', 'iC', 2)

    let resolveUpload: ((v: { pages: PageResponse[]; total_pages: number }) => void) | null = null
    let resolveStaleUpload: ((v: { pages: PageResponse[]; total_pages: number }) => void) | null = null
    let staleSignal: AbortSignal | undefined

    vi.mocked(getPages).mockResolvedValueOnce({
      pages: [pA, pB],
      total_pages: 2,
      max_pages: 100,
    })
    vi.mocked(updatePages)
      // 1. Normal successful upload-to-pages
      .mockResolvedValueOnce({
        pages: [pA, pB, pC],
        total_pages: 3,
      })
      // 2. Upload mutation pending while reorder is queued behind it
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveUpload = resolve
          }),
      )
      // 3. Queued reorder runs after upload; server rejects outdated permutation (422)
      .mockRejectedValueOnce(
        new ApiClientError({
          message: 'page_order must match current stack',
          code: 'invalid_page_order',
          status: 422,
        }),
      )
      // 4. Upload pending when session expires
      .mockImplementationOnce((_sid, _body, signal) => {
        staleSignal = signal
        return new Promise((resolve) => {
          resolveStaleUpload = resolve
        })
      })

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })
    await act(async () => {
      await result.current.session.ensureSession()
    })
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })

    // Normal upload-to-pages works.
    await act(async () => {
      expect(await result.current.mp.addUploadedImagesToPages(['iC'])).toBe(true)
    })
    expect(result.current.mp.pages.map((p) => p.image_id)).toEqual([
      'iA',
      'iB',
      'iC',
    ])

    // Start upload mutation, then queue reorder before upload finishes.
    const pD = mkPage('pD', 'iD', 3)
    let uploadPromise!: Promise<boolean>
    let reorderPromise!: Promise<boolean>
    await act(async () => {
      uploadPromise = result.current.mp.addUploadedImagesToPages(['iD'])
      await Promise.resolve()
      reorderPromise = result.current.mp.reorderPages(['pB', 'pA', 'pC'])
      await Promise.resolve()
    })
    // FIFO serialized: only upload has hit the backend so far.
    expect(updatePages).toHaveBeenCalledTimes(2)
    expect(result.current.mp.pages.map((p) => p.image_id)).toEqual([
      'iB',
      'iA',
      'iC',
    ])

    // Upload resolves late; superseded response must NOT overwrite queued reorder
    // optimistically, then reorder hits backend (422) and rolls back to authoritative [iA,iB,iC,iD].
    await act(async () => {
      resolveUpload?.({ pages: [pA, pB, pC, pD], total_pages: 4 })
      expect(await uploadPromise).toBe(false)
      expect(await reorderPromise).toBe(false)
    })
    expect(updatePages).toHaveBeenCalledTimes(3)
    expect(result.current.mp.error?.code).toBe('invalid_page_order')
    expect(result.current.mp.pages.map((p) => p.image_id)).toEqual([
      'iA',
      'iB',
      'iC',
      'iD',
    ])

    // Session expiry aborts pending upload mutation and ignores stale response.
    let stalePromise!: Promise<boolean>
    await act(async () => {
      stalePromise = result.current.mp.addUploadedImagesToPages(['iE'])
      await Promise.resolve()
    })
    expect(staleSignal?.aborted).toBe(false)
    await act(async () => {
      result.current.session.markSessionExpired()
    })
    expect(staleSignal?.aborted).toBe(true)
    await act(async () => {
      resolveStaleUpload?.({
        pages: [pA, pB, pC, pD, mkPage('pE', 'iE', 4)],
        total_pages: 5,
      })
      expect(await stalePromise).toBe(false)
    })
    expect(result.current.mp.pages).toEqual([])
  })

  it('serializes rapid reorders, reorder+rotate, chained failures, and upload+rotate in FIFO order (S5-R02)', async () => {
    const mkPage = (
      id: string,
      img: string,
      idx: number,
      rot: 0 | 90 | 180 | 270 = 0,
    ): PageResponse => ({
      page_id: id,
      image_id: img,
      order_index: idx,
      rotation_deg: rot,
      width: 400,
      height: 300,
      warped_width: 400,
      warped_height: 300,
      has_warped: true,
      has_enhanced: false,
      auto_detected: true,
      auto_detected_corners: null,
      manual_corners: null,
      detection_confidence: 0.9,
      is_clipped: false,
      needs_manual_review: false,
      is_provisional: true,
      state_revision: 1,
      active_batch_id: null,
      thumbnail_url: `/thumb/${img}`,
      created_at: '2026-12-27T10:00:00Z',
      updated_at: '2026-12-27T10:00:00Z',
    })
    const pA = mkPage('pA', 'iA', 0)
    const pB = mkPage('pB', 'iB', 1)
    const pC = mkPage('pC', 'iC', 2)
    const pD = mkPage('pD', 'iD', 3)

    const callOrder: string[] = []
    let resolveFirstReorder: ((v: { pages: PageResponse[]; total_pages: number }) => void) | null = null
    let resolveSecondReorder: ((v: { pages: PageResponse[]; total_pages: number }) => void) | null = null
    let rejectFailReorder: ((err: unknown) => void) | null = null

    vi.mocked(getPages).mockResolvedValueOnce({
      pages: [pA, pB, pC],
      total_pages: 3,
      max_pages: 100,
    })
    vi.mocked(updatePages).mockImplementation((_sid, body) => {
      callOrder.push(
        body.action === 'reorder'
          ? `reorder:${body.page_order.join(',')}`
          : body.action === 'rotate'
            ? `rotate:${body.page_ids.join(',')}:${body.delta_deg}`
            : `add:${body.image_ids.join(',')}`,
      )
      const idx = callOrder.length
      if (idx === 1) {
        return new Promise((resolve) => {
          resolveFirstReorder = resolve
        })
      }
      if (idx === 2) {
        return new Promise((resolve) => {
          resolveSecondReorder = resolve
        })
      }
      if (idx === 3) {
        return new Promise((_resolve, reject) => {
          rejectFailReorder = reject
        })
      }
      if (idx === 4) {
        return Promise.resolve({
          pages: [
            { ...pC, order_index: 0, rotation_deg: 90 },
            { ...pB, order_index: 1 },
            { ...pA, order_index: 2 },
          ],
          total_pages: 3,
        })
      }
      if (idx === 5) {
        return Promise.reject(
          new ApiClientError({
            message: 'fail 1',
            code: 'internal_error',
            status: 500,
          }),
        )
      }
      if (idx === 6) {
        return Promise.reject(
          new ApiClientError({
            message: 'fail 2',
            code: 'image_processing',
            status: 409,
          }),
        )
      }
      if (idx === 7) {
        return Promise.resolve({
          pages: [
            { ...pC, order_index: 0, rotation_deg: 90 },
            { ...pB, order_index: 1 },
            { ...pA, order_index: 2 },
            pD,
          ],
          total_pages: 4,
        })
      }
      return Promise.resolve({
        pages: [
          { ...pC, order_index: 0, rotation_deg: 90 },
          { ...pB, order_index: 1 },
          { ...pA, order_index: 2 },
          { ...pD, rotation_deg: 90 },
        ],
        total_pages: 4,
      })
    })

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })
    await act(async () => {
      await result.current.session.ensureSession()
    })
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })

    // 1) Two rapid reorders execute strictly in FIFO order.
    let r1!: Promise<boolean>
    let r2!: Promise<boolean>
    await act(async () => {
      r1 = result.current.mp.reorderPages(['pB', 'pA', 'pC'])
      r2 = result.current.mp.reorderPages(['pC', 'pB', 'pA'])
      await Promise.resolve()
    })
    expect(callOrder).toEqual(['reorder:pB,pA,pC'])
    expect(result.current.mp.pages.map((p) => p.page_id)).toEqual([
      'pC',
      'pB',
      'pA',
    ])

    await act(async () => {
      resolveFirstReorder?.({
        pages: [
          { ...pB, order_index: 0 },
          { ...pA, order_index: 1 },
          { ...pC, order_index: 2 },
        ],
        total_pages: 3,
      })
      await Promise.resolve()
      await Promise.resolve()
    })
    expect(callOrder).toEqual(['reorder:pB,pA,pC', 'reorder:pC,pB,pA'])

    await act(async () => {
      resolveSecondReorder?.({
        pages: [
          { ...pC, order_index: 0 },
          { ...pB, order_index: 1 },
          { ...pA, order_index: 2 },
        ],
        total_pages: 3,
      })
      expect(await r1).toBe(false)
      expect(await r2).toBe(true)
    })
    expect(result.current.mp.pages.map((p) => p.page_id)).toEqual([
      'pC',
      'pB',
      'pA',
    ])

    // 2) Failed reorder does NOT block subsequent queued rotation.
    let r3!: Promise<boolean>
    let rot1!: Promise<boolean>
    await act(async () => {
      r3 = result.current.mp.reorderPages(['pA', 'pB', 'pC'])
      rot1 = result.current.mp.rotatePages(['pC'], 90)
      await Promise.resolve()
    })
    await act(async () => {
      rejectFailReorder?.(
        new ApiClientError({
          message: 'boom',
          code: 'internal_error',
          status: 500,
        }),
      )
      expect(await r3).toBe(false)
      expect(await rot1).toBe(true)
    })
    expect(result.current.mp.pages.map((p) => p.page_id)).toEqual([
      'pC',
      'pB',
      'pA',
    ])
    expect(result.current.mp.pages[0].rotation_deg).toBe(90)

    // 3) Chained failures revert to last server-committed stack, NOT failed optimistic stack.
    let rf1!: Promise<boolean>
    let rf2!: Promise<boolean>
    await act(async () => {
      rf1 = result.current.mp.reorderPages(['pB', 'pC', 'pA'])
      rf2 = result.current.mp.reorderPages(['pA', 'pC', 'pB'])
      expect(await rf1).toBe(false)
      expect(await rf2).toBe(false)
    })
    expect(result.current.mp.pages.map((p) => p.page_id)).toEqual([
      'pC',
      'pB',
      'pA',
    ])
    expect(result.current.mp.pages[0].rotation_deg).toBe(90)

    // 4) Upload-to-pages followed immediately by rotate executes in FIFO order.
    let up!: Promise<boolean>
    let rot2!: Promise<boolean>
    await act(async () => {
      up = result.current.mp.addUploadedImagesToPages(['iD'])
      rot2 = result.current.mp.rotatePages(['pD'], 90)
      expect(await up).toBe(false)
      expect(await rot2).toBe(true)
    })
    expect(callOrder.slice(-2)).toEqual(['add:iD', 'rotate:pD:90'])
    expect(result.current.mp.pages.map((p) => p.image_id)).toEqual([
      'iC',
      'iB',
      'iA',
      'iD',
    ])
    expect(result.current.mp.pages[3].rotation_deg).toBe(90)
  })

  it('serializes remove+undo, refresh races, and drops queued mutations on session expiry (S5-R02)', async () => {
    const mkPage = (id: string, img: string, idx: number): PageResponse => ({
      page_id: id,
      image_id: img,
      order_index: idx,
      rotation_deg: 0,
      width: 400,
      height: 300,
      warped_width: 400,
      warped_height: 300,
      has_warped: true,
      has_enhanced: false,
      auto_detected: true,
      auto_detected_corners: null,
      manual_corners: null,
      detection_confidence: 0.9,
      is_clipped: false,
      needs_manual_review: false,
      is_provisional: true,
      state_revision: 1,
      active_batch_id: null,
      thumbnail_url: `/thumb/${img}`,
      created_at: '2026-12-27T10:00:00Z',
      updated_at: '2026-12-27T10:00:00Z',
    })
    const pA = mkPage('pA', 'iA', 0)
    const pB = mkPage('pB', 'iB', 1)
    const pC = mkPage('pC', 'iC', 2)

    let resolveRemove: ((v: { pages: PageResponse[]; total_pages: number }) => void) | null = null
    let resolveReorderForRefresh: ((v: { pages: PageResponse[]; total_pages: number }) => void) | null = null
    let resolveRefreshFirst: ((v: { pages: PageResponse[]; total_pages: number; max_pages: number }) => void) | null = null
    let resolveBlockedOp: ((v: { pages: PageResponse[]; total_pages: number }) => void) | null = null
    let blockedSignal: AbortSignal | undefined

    vi.mocked(getPages)
      // Initial hydration
      .mockResolvedValueOnce({
        pages: [pA, pB, pC],
        total_pages: 3,
        max_pages: 100,
      })
      // Refresh queued behind reorder fails; committed reorder must remain visible.
      .mockRejectedValueOnce(
        new ApiClientError({
          message: 'refresh transient error',
          code: 'internal_error',
          status: 500,
        }),
      )
      // Refresh started before mutation
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveRefreshFirst = resolve
          }),
      )

    vi.mocked(updatePages)
      // removePages(['pB'])
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveRemove = resolve
          }),
      )
      // undoRemovePages() restores iB
      .mockResolvedValueOnce({
        pages: [pA, pB, pC],
        total_pages: 3,
      })
      // reorder before refresh
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveReorderForRefresh = resolve
          }),
      )
      // reorder queued behind refresh
      .mockResolvedValueOnce({
        pages: [
          { ...pC, order_index: 0 },
          { ...pB, order_index: 1 },
          { ...pA, order_index: 2 },
        ],
        total_pages: 3,
      })
      // mutation active during session expiry
      .mockImplementationOnce((_sid, _body, signal) => {
        blockedSignal = signal
        return new Promise((resolve) => {
          resolveBlockedOp = resolve
        })
      })

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })
    await act(async () => {
      await result.current.session.ensureSession()
    })
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })

    // 1) removePages immediately followed by undoRemovePages (without awaiting remove)
    let remP!: Promise<boolean>
    let undoP!: Promise<boolean>
    await act(async () => {
      remP = result.current.mp.removePages(['pB'])
      undoP = result.current.mp.undoRemovePages()
      await Promise.resolve()
    })
    expect(updatePages).toHaveBeenCalledTimes(1)
    await act(async () => {
      resolveRemove?.({
        pages: [pA, { ...pC, order_index: 1 }],
        total_pages: 2,
      })
      expect(await remP).toBe(false)
      expect(await undoP).toBe(true)
    })
    expect(updatePages).toHaveBeenCalledTimes(2)
    expect(result.current.mp.pages.map((p) => p.image_id)).toEqual([
      'iA',
      'iB',
      'iC',
    ])

    // 2) refreshPages queued behind pending mutation waits, and failure preserves committed mutation.
    let mutP!: Promise<boolean>
    let refP!: Promise<void>
    await act(async () => {
      mutP = result.current.mp.reorderPages(['pB', 'pA', 'pC'])
      refP = result.current.mp.refreshPages()
      await Promise.resolve()
    })
    expect(getPages).toHaveBeenCalledTimes(1)
    await act(async () => {
      resolveReorderForRefresh?.({
        pages: [
          { ...pB, order_index: 0 },
          { ...pA, order_index: 1 },
          { ...pC, order_index: 2 },
        ],
        total_pages: 3,
      })
      await mutP
      await refP
    })
    expect(getPages).toHaveBeenCalledTimes(2)
    expect(result.current.mp.pages.map((p) => p.page_id)).toEqual([
      'pB',
      'pA',
      'pC',
    ])

    // 3) refreshPages started first does not overwrite a newer queued mutation.
    let refFirst!: Promise<void>
    let mutAfterRef!: Promise<boolean>
    await act(async () => {
      refFirst = result.current.mp.refreshPages()
      await Promise.resolve()
      mutAfterRef = result.current.mp.reorderPages(['pC', 'pB', 'pA'])
      await Promise.resolve()
    })
    expect(updatePages).toHaveBeenCalledTimes(3)
    await act(async () => {
      resolveRefreshFirst?.({
        pages: [pA, pB, pC],
        total_pages: 3,
        max_pages: 100,
      })
      await refFirst
      expect(await mutAfterRef).toBe(true)
    })
    expect(result.current.mp.pages.map((p) => p.page_id)).toEqual([
      'pC',
      'pB',
      'pA',
    ])

    // 4) Session expiry while op1 is running and op2 is queued: op1 aborts, op2 never hits backend!
    let op1!: Promise<boolean>
    let op2!: Promise<boolean>
    const callsBefore = vi.mocked(updatePages).mock.calls.length
    await act(async () => {
      op1 = result.current.mp.rotatePages(['pC'], 90)
      op2 = result.current.mp.rotatePages(['pB'], 90)
      await Promise.resolve()
    })
    expect(blockedSignal?.aborted).toBe(false)
    await act(async () => {
      result.current.session.markSessionExpired()
    })
    expect(blockedSignal?.aborted).toBe(true)
    await act(async () => {
      resolveBlockedOp?.({ pages: [pC, pB, pA], total_pages: 3 })
      expect(await op1).toBe(false)
      expect(await op2).toBe(false)
    })
    // Queued op2 never invoked updatePagesApi!
    expect(vi.mocked(updatePages).mock.calls.length).toBe(callsBefore + 1)
    expect(result.current.mp.pages).toEqual([])
  })

  it('prunes restored undo entry and yields queue cleanly when reorder is queued during undo (M-S5-01 / S5-R02)', async () => {
    const mkPage = (id: string, img: string, idx: number): PageResponse => ({
      page_id: id,
      image_id: img,
      order_index: idx,
      rotation_deg: 0,
      width: 400,
      height: 300,
      warped_width: 400,
      warped_height: 300,
      has_warped: true,
      has_enhanced: false,
      auto_detected: true,
      auto_detected_corners: null,
      manual_corners: null,
      detection_confidence: 0.9,
      is_clipped: false,
      needs_manual_review: false,
      is_provisional: true,
      state_revision: 1,
      active_batch_id: null,
      thumbnail_url: `/thumb/${img}`,
      created_at: '2026-12-27T10:00:00Z',
      updated_at: '2026-12-27T10:00:00Z',
    })
    const pA = mkPage('pA', 'iA', 0)
    const pB = mkPage('pB', 'iB', 1)
    const pC = mkPage('pC', 'iC', 2)
    const pD = mkPage('pD', 'iD', 3)

    let resolveUndoAdd: ((v: { pages: PageResponse[]; total_pages: number }) => void) | null = null
    vi.mocked(getPages).mockResolvedValueOnce({
      pages: [pA, pB, pC, pD],
      total_pages: 4,
      max_pages: 100,
    })
    vi.mocked(updatePages)
      .mockResolvedValueOnce({
        pages: [pA, { ...pC, order_index: 1 }],
        total_pages: 2,
      })
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveUndoAdd = resolve
          }),
      )
      // Queued reorder hits server after iB was restored; server rejects stale permutation (422).
      .mockRejectedValueOnce(
        new ApiClientError({
          message: 'page_order mismatch',
          code: 'invalid_page_order',
          status: 422,
        }),
      )

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await result.current.session.ensureSession()
    })
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })
    await act(async () => {
      await result.current.mp.removePages(['pB', 'pD'])
    })

    let undoPromise!: Promise<boolean>
    let reorderPromise!: Promise<boolean>
    await act(async () => {
      undoPromise = result.current.mp.undoRemovePages()
      await Promise.resolve()
      reorderPromise = result.current.mp.reorderPages(['pC', 'pA'])
      await Promise.resolve()
    })
    // Strict FIFO serialization: only undo's add for iB is in flight.
    expect(updatePages).toHaveBeenCalledTimes(2)

    await act(async () => {
      resolveUndoAdd?.({ pages: [pA, pB, pC], total_pages: 3 })
      expect(await undoPromise).toBe(false)
      expect(await reorderPromise).toBe(false)
    })
    // No redundant GET /pages needed; rollback preserves restored iB and retains only iD.
    expect(getPages).toHaveBeenCalledTimes(1)
    expect(updatePages).toHaveBeenCalledTimes(3)
    expect(result.current.mp.pages.map((p) => p.image_id)).toEqual([
      'iA',
      'iB',
      'iC',
    ])
    expect(
      result.current.mp.lastRemovedPages?.restoreEntries.map((e) => e.imageId),
    ).toEqual(['iD'])
  })

  it('aborts undo restoration and ignores delayed response on session expiry/reset (M-S5-01)', async () => {
    const mkPage = (id: string, img: string, idx: number): PageResponse => ({
      page_id: id,
      image_id: img,
      order_index: idx,
      rotation_deg: 0,
      width: 400,
      height: 300,
      warped_width: 400,
      warped_height: 300,
      has_warped: true,
      has_enhanced: false,
      auto_detected: true,
      auto_detected_corners: null,
      manual_corners: null,
      detection_confidence: 0.9,
      is_clipped: false,
      needs_manual_review: false,
      is_provisional: true,
      state_revision: 1,
      active_batch_id: null,
      thumbnail_url: `/thumb/${img}`,
      created_at: '2026-12-27T10:00:00Z',
      updated_at: '2026-12-27T10:00:00Z',
    })
    const pA = mkPage('pA', 'iA', 0)
    const pB = mkPage('pB', 'iB', 1)

    let capturedSignal: AbortSignal | undefined
    let resolveUndoAdd: ((v: { pages: PageResponse[]; total_pages: number }) => void) | null = null
    vi.mocked(getPages).mockResolvedValueOnce({
      pages: [pA, pB],
      total_pages: 2,
      max_pages: 100,
    })
    vi.mocked(updatePages)
      .mockResolvedValueOnce({ pages: [pA], total_pages: 1 })
      .mockImplementationOnce((_sid, _body, signal) => {
        capturedSignal = signal
        return new Promise((resolve) => {
          resolveUndoAdd = resolve
        })
      })

    const { result } = renderHook(() => useCombined(), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await result.current.session.ensureSession()
    })
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })
    await act(async () => {
      await result.current.mp.removePages(['pB'])
    })

    let undoPromise!: Promise<boolean>
    await act(async () => {
      undoPromise = result.current.mp.undoRemovePages()
      await Promise.resolve()
    })
    expect(capturedSignal?.aborted).toBe(false)

    await act(async () => {
      result.current.session.markSessionExpired()
    })
    expect(capturedSignal?.aborted).toBe(true)

    await act(async () => {
      resolveUndoAdd?.({ pages: [pA, pB], total_pages: 2 })
      expect(await undoPromise).toBe(false)
    })
    expect(result.current.mp.pages).toEqual([])
    expect(result.current.mp.lastRemovedPages).toBeNull()
  })
})
