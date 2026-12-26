import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ScanControlsPanel from './ScanControlsPanel'

afterEach(() => {
  cleanup()
})

describe('ScanControlsPanel', () => {
  it('supports enhancement selection, reset, preview switching, and export', async () => {
    const user = userEvent.setup()
    const onPreviewModeChange = vi.fn()
    const onApplyEnhancement = vi.fn()
    const onExport = vi.fn()

    render(
      <ScanControlsPanel
        sessionId="22222222-2222-4222-8222-222222222222"
        phase="idle"
        isBusy={false}
        detection={{
          corners: [
            [0, 0],
            [100, 0],
            [100, 100],
            [0, 100],
          ],
          confidence: 0.9,
          auto_detected: true,
          is_clipped: false,
          pipeline_id: 'provisional_classical_seg_contour_v1',
          pipeline_version: '0.1.0-provisional',
          is_provisional: true,
          failure_reason: null,
        }}
        scan={{
          scan_id: '44444444-4444-4444-8444-444444444444',
          width: 600,
          height: 800,
          preview_url: '/api/v1/sessions/s/images/i?variant=warped_preview',
          ordered_corners: [
            [0, 0],
            [100, 0],
            [100, 100],
            [0, 100],
          ],
          auto_detected: true,
        }}
        enhancement={null}
        lastExport={{
          export_id: '55555555-5555-4555-8555-555555555555',
          download_url: '/api/v1/sessions/s/exports/e',
          filename: 'scan.pdf',
          format: 'pdf',
          size_bytes: 4096,
        }}
        previewMode="warped"
        onPreviewModeChange={onPreviewModeChange}
        onApplyEnhancement={onApplyEnhancement}
        onExport={onExport}
      />,
    )

    // Enhanced preview disabled until enhancement exists
    expect(screen.getByRole('button', { name: 'Enhanced' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Original', pressed: false }))
    expect(onPreviewModeChange).toHaveBeenCalledWith('original')

    await user.click(screen.getByRole('button', { name: 'Colour' }))
    await user.click(screen.getByRole('button', { name: /apply enhancement/i }))
    expect(onApplyEnhancement).toHaveBeenCalledWith({
      mode: 'colour',
      brightness: 0,
      contrast: 1,
      sharpen: 0,
    })

    await user.click(screen.getByRole('button', { name: /export & download/i }))
    expect(onExport).toHaveBeenCalledWith({
      format: 'pdf',
      quality: 90,
      pdfPageSize: 'auto',
      filename: '',
    })

    expect(screen.getByRole('link', { name: 'scan.pdf' })).toHaveAttribute(
      'download',
      'scan.pdf',
    )
    expect(screen.getByText(/provisional baseline/i)).toBeInTheDocument()
  })

  it('disables sharpening in Otsu mode, sends sharpen=0, and resets controls locally', async () => {
    const user = userEvent.setup()
    const onApplyEnhancement = vi.fn()

    render(
      <ScanControlsPanel
        sessionId="22222222-2222-4222-8222-222222222222"
        phase="idle"
        isBusy={false}
        detection={null}
        scan={{
          scan_id: '44444444-4444-4444-8444-444444444444',
          width: 600,
          height: 800,
          preview_url: '/api/v1/sessions/s/images/i?variant=warped_preview',
          ordered_corners: [
            [0, 0],
            [100, 0],
            [100, 100],
            [0, 100],
          ],
          auto_detected: true,
        }}
        enhancement={null}
        lastExport={null}
        previewMode="warped"
        onPreviewModeChange={vi.fn()}
        onApplyEnhancement={onApplyEnhancement}
        onExport={vi.fn()}
      />,
    )

    const brightnessSlider = screen.getByRole('slider', { name: /brightness/i })
    const contrastSlider = screen.getByRole('slider', { name: /contrast/i })
    const sharpenSlider = screen.getByRole('slider', { name: /sharpening/i })

    fireEvent.change(brightnessSlider, { target: { value: '25' } })
    fireEvent.change(contrastSlider, { target: { value: '1.5' } })
    fireEvent.change(sharpenSlider, { target: { value: '1.2' } })

    // Selecting Otsu disables sharpening and submits sharpen: 0.
    await user.click(screen.getByRole('button', { name: 'Otsu' }))
    expect(sharpenSlider).toBeDisabled()
    await user.click(screen.getByRole('button', { name: /apply enhancement/i }))
    expect(onApplyEnhancement).toHaveBeenLastCalledWith({
      mode: 'otsu',
      brightness: 25,
      contrast: 1.5,
      sharpen: 0,
    })

    // Reset restores defaults locally without calling onApplyEnhancement.
    expect(
      screen.getByText(/reset restores control values only/i),
    ).toBeInTheDocument()
    onApplyEnhancement.mockClear()
    await user.click(screen.getByRole('button', { name: 'Reset' }))
    expect(onApplyEnhancement).not.toHaveBeenCalled()
    expect(
      screen.getByRole('group', { name: 'Enhancement mode' }).querySelector(
        'button[aria-pressed="true"]',
      ),
    ).toHaveTextContent('Original')
    expect(brightnessSlider).toHaveValue('0')
    expect(contrastSlider).toHaveValue('1')
    expect(sharpenSlider).toHaveValue('0')
    expect(sharpenSlider).not.toBeDisabled()
  })
})
