import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  buildFullFrameCorners,
  clampCorner,
  normalizeRotationDeg,
  nudgeCorner,
  validateQuad,
} from '../../utils/geometry'
import ComparisonView from './ComparisonView'
import CornerInspector from './CornerInspector'
import ShortcutGuideModal from './ShortcutGuideModal'
import ZoomPanViewport from './ZoomPanViewport'
import {
  LIVE_PREVIEW_DEBOUNCE_MS,
  useDocumentScanner,
} from '../../hooks/useDocumentScanner'
import * as api from '../../services/api'
import type { CornerPoint, ScanResponse, UploadedDocumentImage } from '../../types/api'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.useRealTimers()
})

const SAMPLE_IMAGE: UploadedDocumentImage = {
  imageId: '11111111-1111-4111-8111-111111111111',
  sessionId: '22222222-2222-4222-8222-222222222222',
  width: 800,
  height: 1000,
  format: 'PNG',
  previewUrl: '/api/v1/sessions/s/images/i',
  fileName: 'doc.png',
  sizeBytes: 12345,
  uploadedAt: '2026-12-26T00:00:00Z',
}

describe('geometry utilities (F45-F52)', () => {
  it('validates convex quads and rejects bowtie/oob/degenerate quads', () => {
    expect(
      validateQuad(
        [
          [50, 50],
          [750, 50],
          [750, 950],
          [50, 950],
        ],
        800,
        1000,
      ).valid,
    ).toBe(true)

    // Bowtie self-intersecting quad
    expect(
      validateQuad(
        [
          [50, 50],
          [750, 950],
          [750, 50],
          [50, 950],
        ],
        800,
        1000,
      ).valid,
    ).toBe(false)

    // Out of bounds
    expect(
      validateQuad(
        [
          [-10, 50],
          [750, 50],
          [750, 950],
          [50, 950],
        ],
        800,
        1000,
      ).valid,
    ).toBe(false)
  })

  it('clamps corners, nudges safely, and normalizes rotation to [-180, 180)', () => {
    expect(clampCorner([-20, 1200], 800, 1000)).toEqual([0, 999])
    const base = buildFullFrameCorners(800, 1000)
    expect(nudgeCorner(base, 0, 5, 20, 800, 1000)[0]).toEqual([5, 20])
    expect(normalizeRotationDeg(180)).toBe(-180)
    expect(normalizeRotationDeg(270)).toBe(-90)
    expect(normalizeRotationDeg(-180)).toBe(-180)
    expect(normalizeRotationDeg(90)).toBe(90)
  })
})

describe('Stage 3 components', () => {
  it('CornerInspector supports numeric edits, nudges, and disables Save on invalid quad', () => {
    const onChange = vi.fn()
    const onCommit = vi.fn()
    const corners: CornerPoint[] = [
      [100, 100],
      [700, 100],
      [700, 900],
      [100, 900],
    ]

    const { rerender } = render(
      <CornerInspector
        corners={corners}
        imageWidth={800}
        imageHeight={1000}
        activeCornerIndex={0}
        canUndo={true}
        canRedo={false}
        isBusy={false}
        isUpdating={false}
        onSelectCorner={vi.fn()}
        onCornersChange={onChange}
        onUndo={vi.fn()}
        onRedo={vi.fn()}
        onResetAuto={vi.fn()}
        onResetFullFrame={vi.fn()}
        onResetInset={vi.fn()}
        onCommit={onCommit}
      />,
    )

    fireEvent.click(screen.getByLabelText('Nudge right'))
    expect(onChange).toHaveBeenCalledTimes(1)
    expect(onChange.mock.calls[0][0][0]).toEqual([105, 100])

    // Rerender with bowtie quad -> Save button disabled and alert shown
    rerender(
      <CornerInspector
        corners={[
          [100, 100],
          [700, 900],
          [700, 100],
          [100, 900],
        ]}
        imageWidth={800}
        imageHeight={1000}
        activeCornerIndex={0}
        canUndo={true}
        canRedo={false}
        isBusy={false}
        isUpdating={false}
        onSelectCorner={vi.fn()}
        onCornersChange={onChange}
        onUndo={vi.fn()}
        onRedo={vi.fn()}
        onResetAuto={vi.fn()}
        onResetFullFrame={vi.fn()}
        onResetInset={vi.fn()}
        onCommit={onCommit}
      />,
    )
    expect(screen.getByRole('alert')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Save corners' })).toHaveProperty(
      'disabled',
      true,
    )
  })

  it('ComparisonView renders side-by-side and interactive split slider', () => {
    const { rerender } = render(
      <ComparisonView
        layout="side_by_side"
        beforeUrl="/before.jpg"
        afterUrl="/after.jpg"
        beforeLabel="Original"
        afterLabel="Warped"
      />,
    )
    expect(screen.getByTestId('comparison-side-by-side')).toBeTruthy()

    rerender(
      <ComparisonView
        layout="split"
        beforeUrl="/before.jpg"
        afterUrl="/after.jpg"
        beforeLabel="Warped"
        afterLabel="Enhanced"
      />,
    )
    const slider = screen.getByLabelText('Before and after comparison split position')
    fireEvent.change(slider, { target: { value: '75' } })
    expect(screen.getByText('75%')).toBeTruthy()
  })

  it('ZoomPanViewport clamps 100%-400% zoom, resets on Fit, and exposes 2x-4x loupe', () => {
    const onZoomChange = vi.fn()
    const onPanChange = vi.fn()
    const onFit = vi.fn()
    const onLoupeZoomChange = vi.fn()

    render(
      <ZoomPanViewport
        zoom={2}
        panX={10}
        panY={20}
        onZoomChange={onZoomChange}
        onPanChange={onPanChange}
        onFit={onFit}
        loupeZoom={3}
        onLoupeZoomChange={onLoupeZoomChange}
        showLoupeControl
      >
        <div>Canvas</div>
      </ZoomPanViewport>,
    )

    expect(screen.getByTestId('zoom-level').textContent).toBe('200%')
    fireEvent.click(screen.getByLabelText('Zoom in'))
    expect(onZoomChange).toHaveBeenCalledWith(2.5)
    fireEvent.click(screen.getByRole('button', { name: 'Fit' }))
    expect(onFit).toHaveBeenCalledTimes(1)
    fireEvent.change(screen.getByLabelText('Loupe magnification'), {
      target: { value: '4' },
    })
    expect(onLoupeZoomChange).toHaveBeenCalledWith(4)
  })

  it('ShortcutGuideModal toggles visibility and lists Reset and Apply shortcuts', () => {
    const onClose = vi.fn()
    const { rerender } = render(<ShortcutGuideModal open={false} onClose={onClose} />)
    expect(screen.queryByRole('dialog')).toBeNull()

    rerender(<ShortcutGuideModal open={true} onClose={onClose} />)
    expect(screen.getByRole('dialog')).toBeTruthy()
    expect(screen.getByText('Reset corners to auto boundary')).toBeTruthy()
    expect(screen.getByText('X')).toBeTruthy()
    expect(screen.getByText('Apply changes (save corners / scan)')).toBeTruthy()
    expect(screen.getByText('Ctrl/Cmd + Enter')).toBeTruthy()
    fireEvent.click(screen.getByLabelText('Close shortcut guide'))
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})

describe('useDocumentScanner Stage 3 async lifecycle (Risk B)', () => {
  it('debounces live preview and ignores stale out-of-order responses', async () => {
    vi.useFakeTimers()

    let resolveFirst!: (val: ScanResponse) => void
    let resolveSecond!: (val: ScanResponse) => void
    const firstPromise = new Promise<ScanResponse>((res) => {
      resolveFirst = res
    })
    const secondPromise = new Promise<ScanResponse>((res) => {
      resolveSecond = res
    })

    const scanSpy = vi
      .spyOn(api, 'scanDocument')
      .mockReturnValueOnce(firstPromise)
      .mockReturnValueOnce(secondPromise)

    const { result } = renderHook(() => useDocumentScanner(SAMPLE_IMAGE))

    act(() => {
      result.current.scheduleLivePreview({ rotationDeg: 10 })
    })
    act(() => {
      vi.advanceTimersByTime(LIVE_PREVIEW_DEBOUNCE_MS + 10)
    })
    expect(scanSpy).toHaveBeenCalledTimes(1)

    act(() => {
      result.current.scheduleLivePreview({ rotationDeg: 20 })
    })
    act(() => {
      vi.advanceTimersByTime(LIVE_PREVIEW_DEBOUNCE_MS + 10)
    })
    expect(scanSpy).toHaveBeenCalledTimes(2)

    // Newer response resolves FIRST
    await act(async () => {
      resolveSecond({
        scan_id: '33333333-3333-4333-8333-333333333333',
        width: 400,
        height: 500,
        preview_url: '/api/v1/sessions/s/images/i?variant=warped_preview_live&seq=2',
        ordered_corners: buildFullFrameCorners(800, 1000),
        auto_detected: false,
        preview_only: true,
      })
      await Promise.resolve()
    })
    expect(result.current.livePreviewUrl).toContain('seq=2')

    // Older response resolves LATER -> must NOT overwrite seq=2
    await act(async () => {
      resolveFirst({
        scan_id: '44444444-4444-4444-8444-444444444444',
        width: 400,
        height: 500,
        preview_url: '/api/v1/sessions/s/images/i?variant=warped_preview_live&seq=1',
        ordered_corners: buildFullFrameCorners(800, 1000),
        auto_detected: false,
        preview_only: true,
      })
      await Promise.resolve()
    })
    expect(result.current.livePreviewUrl).toContain('seq=2')
  })

  it('supports corner undo/redo history and commitCorners PUT /corners', async () => {
    const updateSpy = vi.spyOn(api, 'updateCorners').mockResolvedValue({
      corners: [
        [50, 50],
        [750, 50],
        [750, 950],
        [50, 950],
      ],
      is_valid: true,
      preview_url: '/api/v1/sessions/s/images/i?variant=original',
    })

    const { result } = renderHook(() => useDocumentScanner(SAMPLE_IMAGE))
    const initial: CornerPoint[] = [
      [40, 40],
      [750, 50],
      [750, 950],
      [50, 950],
    ]
    const edited: CornerPoint[] = [
      [50, 50],
      [750, 50],
      [750, 950],
      [50, 950],
    ]

    act(() => {
      result.current.setManualCorners(initial, false)
    })
    act(() => {
      result.current.setManualCorners(edited, true)
    })
    expect(result.current.canUndo).toBe(true)

    act(() => {
      result.current.undoCorners()
    })
    expect(result.current.manualCorners?.[0]).toEqual([40, 40])
    expect(result.current.canRedo).toBe(true)

    act(() => {
      result.current.redoCorners()
    })
    expect(result.current.manualCorners?.[0]).toEqual([50, 50])

    let ok = false
    await act(async () => {
      ok = await result.current.commitCorners()
    })
    expect(ok).toBe(true)
    expect(updateSpy).toHaveBeenCalledWith(
      SAMPLE_IMAGE.sessionId,
      SAMPLE_IMAGE.imageId,
      edited,
      expect.any(AbortSignal),
    )
  })
})
