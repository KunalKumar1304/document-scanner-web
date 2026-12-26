import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import * as api from '../services/api'
import type { UploadedDocumentImage } from '../types/api'
import { useDocumentScanner } from './useDocumentScanner'

const sampleImage: UploadedDocumentImage = {
  imageId: '11111111-1111-4111-8111-111111111111',
  sessionId: '22222222-2222-4222-8222-222222222222',
  width: 800,
  height: 1000,
  format: 'PNG',
  previewUrl:
    '/api/v1/sessions/22222222-2222-4222-8222-222222222222/images/11111111-1111-4111-8111-111111111111',
  fileName: 'doc.png',
  sizeBytes: 12345,
  uploadedAt: '2026-12-26T00:00:00Z',
}

const sampleImage2: UploadedDocumentImage = {
  ...sampleImage,
  imageId: '33333333-3333-4333-8333-333333333333',
  fileName: 'doc2.png',
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('useDocumentScanner', () => {
  it('runs detect -> scan -> enhance -> export workflow and switches preview modes', async () => {
    vi.spyOn(api, 'detectDocument').mockResolvedValue({
      corners: [
        [100, 100],
        [700, 100],
        [700, 900],
        [100, 900],
      ],
      confidence: 0.91,
      auto_detected: true,
      is_clipped: false,
      pipeline_id: 'provisional_classical_seg_contour_v1',
      pipeline_version: '0.1.0-provisional',
      is_provisional: true,
      failure_reason: null,
    })
    vi.spyOn(api, 'scanDocument').mockResolvedValue({
      scan_id: '44444444-4444-4444-8444-444444444444',
      width: 600,
      height: 800,
      preview_url: `${sampleImage.previewUrl}?variant=warped_preview`,
      ordered_corners: [
        [100, 100],
        [700, 100],
        [700, 900],
        [100, 900],
      ],
      auto_detected: true,
    })
    vi.spyOn(api, 'enhanceDocument').mockResolvedValue({
      scan_id: '44444444-4444-4444-8444-444444444444',
      preview_url: `${sampleImage.previewUrl}?variant=enhanced_preview`,
      applied_params: {
        mode: 'colour',
        brightness: 5,
        contrast: 1.1,
        sharpen: 0.2,
      },
    })
    vi.spyOn(api, 'exportDocument').mockResolvedValue({
      export_id: '55555555-5555-4555-8555-555555555555',
      download_url:
        '/api/v1/sessions/22222222-2222-4222-8222-222222222222/exports/55555555-5555-4555-8555-555555555555',
      filename: 'receipt.pdf',
      format: 'pdf',
      size_bytes: 2048,
    })
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {})

    const { result } = renderHook(() => useDocumentScanner(sampleImage))

    await act(async () => {
      await result.current.detect()
    })
    expect(result.current.detection?.auto_detected).toBe(true)
    expect(result.current.previewMode).toBe('original')

    await act(async () => {
      await result.current.runScan()
    })
    expect(result.current.scan?.width).toBe(600)
    expect(result.current.previewMode).toBe('warped')
    expect(result.current.activePreviewUrl).toContain('variant=warped_preview')

    await act(async () => {
      await result.current.applyEnhancement({
        mode: 'colour',
        brightness: 5,
        contrast: 1.1,
        sharpen: 0.2,
      })
    })
    expect(result.current.enhancement?.applied_params.mode).toBe('colour')
    expect(result.current.previewMode).toBe('enhanced')
    expect(result.current.activePreviewUrl).toContain(
      'variant=enhanced_preview',
    )

    await act(async () => {
      await result.current.runExport({ format: 'pdf', filename: 'receipt' })
    })
    expect(result.current.lastExport?.filename).toBe('receipt.pdf')
    expect(clickSpy).toHaveBeenCalledTimes(1)
  })

  it('prevents duplicate concurrent requests and discards stale responses on image change', async () => {
    let resolveFirst!: (value: api.ApiClientError | unknown) => void
    const pendingDetect = new Promise<never>((resolve) => {
      resolveFirst = resolve as (value: unknown) => void
    })
    const detectSpy = vi
      .spyOn(api, 'detectDocument')
      .mockReturnValue(pendingDetect)

    const { result, rerender } = renderHook(
      ({ img }) => useDocumentScanner(img),
      { initialProps: { img: sampleImage } },
    )

    let firstPromise!: Promise<unknown>
    act(() => {
      firstPromise = result.current.detect()
      // Second call while first is in flight must be ignored.
      void result.current.detect()
    })
    expect(detectSpy).toHaveBeenCalledTimes(1)

    // Switch active image before the first detect resolves.
    rerender({ img: sampleImage2 })

    await act(async () => {
      resolveFirst({
        corners: [
          [0, 0],
          [100, 0],
          [100, 100],
          [0, 100],
        ],
        confidence: 0.8,
        auto_detected: true,
        is_clipped: false,
        pipeline_id: 'p',
        pipeline_version: '0.1',
        is_provisional: true,
        failure_reason: null,
      })
      await firstPromise
    })

    // Stale detection from sampleImage must not leak onto sampleImage2.
    expect(result.current.detection).toBeNull()
    expect(result.current.phase).toBe('idle')
  })

  it('maps API errors cleanly without throwing', async () => {
    vi.spyOn(api, 'scanDocument').mockRejectedValue(
      new api.ApiClientError({
        message: 'Invalid quad',
        code: 'invalid_quad',
        status: 422,
        correlationId: 'corr-123',
      }),
    )

    const { result } = renderHook(() => useDocumentScanner(sampleImage))
    await act(async () => {
      await result.current.runScan()
    })

    expect(result.current.error?.code).toBe('invalid_quad')
    expect(result.current.error?.title).toBe('Invalid Document Corners')
    expect(result.current.error?.correlationId).toBe('corr-123')
  })

  it('sends empty body on scan when detection fell back (auto_detected=false)', async () => {
    vi.spyOn(api, 'detectDocument').mockResolvedValue({
      corners: [
        [40, 50],
        [760, 50],
        [760, 950],
        [40, 950],
      ],
      confidence: 0.12,
      auto_detected: false,
      is_clipped: false,
      pipeline_id: 'provisional_classical_seg_contour_v1',
      pipeline_version: '0.1.0-provisional',
      is_provisional: true,
      failure_reason: 'no_document_above_threshold',
    })
    const scanSpy = vi.spyOn(api, 'scanDocument').mockResolvedValue({
      scan_id: '44444444-4444-4444-8444-444444444444',
      width: 720,
      height: 900,
      preview_url: `${sampleImage.previewUrl}?variant=warped_preview`,
      ordered_corners: [
        [40, 50],
        [760, 50],
        [760, 950],
        [40, 950],
      ],
      auto_detected: false,
    })

    const { result } = renderHook(() => useDocumentScanner(sampleImage))
    await act(async () => {
      await result.current.detect()
    })
    await act(async () => {
      await result.current.runScan()
    })

    expect(scanSpy).toHaveBeenCalledWith(
      sampleImage.sessionId,
      sampleImage.imageId,
      {},
      expect.any(AbortSignal),
    )
  })

  it('handles export failures cleanly and clears busy state', async () => {
    vi.spyOn(api, 'scanDocument').mockResolvedValue({
      scan_id: '44444444-4444-4444-8444-444444444444',
      width: 600,
      height: 800,
      preview_url: `${sampleImage.previewUrl}?variant=warped_preview`,
      ordered_corners: [
        [0, 0],
        [600, 0],
        [600, 800],
        [0, 800],
      ],
      auto_detected: true,
    })
    vi.spyOn(api, 'exportDocument').mockRejectedValue(
      new api.ApiClientError({
        message: 'Export unavailable',
        code: 'export_not_found',
        status: 404,
        correlationId: 'exp-err-1',
      }),
    )

    const { result } = renderHook(() => useDocumentScanner(sampleImage))
    await act(async () => {
      await result.current.runScan()
    })
    await act(async () => {
      await result.current.runExport({ format: 'png' })
    })

    expect(result.current.error?.code).toBe('export_not_found')
    expect(result.current.error?.title).toBe('Export Not Found')
    expect(result.current.error?.correlationId).toBe('exp-err-1')
    expect(result.current.phase).toBe('idle')
    expect(result.current.isBusy).toBe(false)
  })
})
