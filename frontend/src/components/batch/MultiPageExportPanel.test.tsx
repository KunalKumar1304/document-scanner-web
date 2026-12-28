import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiClientError } from '../../services/api'
import type { BatchStatusResponse, PageResponse } from '../../types/api'
import MultiPageExportPanel from './MultiPageExportPanel'

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>()
  return {
    ...actual,
    exportMultipage: vi.fn(),
  }
})

import { exportMultipage } from '../../services/api'

function makePage(idx: number, needsReview = false): PageResponse {
  return {
    page_id: `page-${idx}`,
    image_id: `img-${idx}`,
    order_index: idx - 1,
    rotation_deg: 0,
    width: 600,
    height: 800,
    warped_width: 600,
    warped_height: 800,
    has_warped: true,
    has_enhanced: false,
    auto_detected: true,
    auto_detected_corners: null,
    manual_corners: null,
    detection_confidence: 0.9,
    is_clipped: false,
    needs_manual_review: needsReview,
    is_provisional: true,
    state_revision: 1,
    active_batch_id: null,
    thumbnail_url: `/thumb/${idx}`,
    created_at: '2026-12-27T10:00:00Z',
    updated_at: '2026-12-27T10:00:00Z',
  }
}

const SAMPLE_BATCH: BatchStatusResponse = {
  batch_id: 'batch-exp-1',
  job_id: 'job-1',
  status: 'completed_with_errors',
  is_provisional: true,
  preset_name: 'Batch Export',
  retried_from_batch_id: null,
  add_to_pages: true,
  progress: {
    total_items: 2,
    queued_count: 0,
    processing_count: 0,
    completed_count: 1,
    needs_review_count: 0,
    failed_count: 1,
    cancelled_count: 0,
    percent: 100,
    retry_eligible_count: 1,
  },
  items: [],
  created_at: '2026-12-27T10:00:00Z',
  updated_at: '2026-12-27T10:00:02Z',
}

describe('MultiPageExportPanel', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  afterEach(() => {
    cleanup()
  })

  it('configures PDF/ZIP options, previews sanitized filenames, warns on review items, and renders download + skipped warnings', async () => {
    const user = userEvent.setup()
    vi.mocked(exportMultipage).mockResolvedValueOnce({
      export_id: 'exp-123',
      download_url: '/api/v1/sessions/sess-1/exports/exp-123',
      filename: 'scanned_document.zip',
      format: 'zip',
      size_bytes: 51200,
      page_count: 1,
      skipped_items: [{ image_id: 'img-bad', reason_code: 'scan_required' }],
    })

    render(
      <MultiPageExportPanel
        sessionId="sess-1"
        pages={[makePage(1, true), makePage(2)]}
        selectedPageIds={['page-1']}
        activeBatch={SAMPLE_BATCH}
      />,
    )

    expect(screen.getByText('Review-needed items included')).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Export format'), 'zip')
    await user.selectOptions(screen.getByLabelText('ZIP member format'), 'png')
    await user.selectOptions(screen.getByLabelText('Source'), 'batch_completed')
    await user.selectOptions(screen.getByLabelText('Resolution (DPI)'), '300')
    await user.selectOptions(screen.getByLabelText('Paper size'), 'id_card')
    await user.selectOptions(screen.getByLabelText('Fit mode'), 'cover')
    await user.click(screen.getByRole('button', { name: 'Archival (95)' }))

    const qualitySlider = screen.getByLabelText(/Custom quality:/i)
    fireEvent.change(qualitySlider, { target: { value: '77' } })

    const pngSlider = screen.getByLabelText(/PNG compression level:/i)
    fireEvent.change(pngSlider, { target: { value: '8' } })

    // Windows reserved device name + extension sanitizes cleanly in live preview.
    const prefixInput = screen.getByLabelText('Filename prefix')
    await user.clear(prefixInput)
    await user.type(prefixInput, 'CON.txt')
    expect(screen.getByText(/scanned_document\.zip/i)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Export ZIP' }))
    await waitFor(() =>
      expect(screen.getByText('Export ready: scanned_document.zip')).toBeInTheDocument(),
    )

    expect(exportMultipage).toHaveBeenCalledWith(
      'sess-1',
      expect.objectContaining({
        batch_id: 'batch-exp-1',
        format: 'zip',
        item_format: 'png',
        quality: 77,
        quality_tier: null,
        dpi: 300,
        pdf_page_size: 'id_card',
        fit_mode: 'cover',
        png_compress_level: 8,
      }),
      expect.any(AbortSignal),
    )
    expect(
      screen.getByRole('link', { name: 'Download ZIP' }),
    ).toHaveAttribute('href', '/api/v1/sessions/sess-1/exports/exp-123')
    expect(screen.getByText('1 item(s) skipped')).toBeInTheDocument()
  })

  it('enables completed-batch export only when completed or needs_review items exist (S5-R03)', async () => {
    const user = userEvent.setup()
    const makeBatch = (
      completed: number,
      needsReview: number,
      failed: number,
      queued: number,
      processing: number,
    ): BatchStatusResponse => ({
      ...SAMPLE_BATCH,
      progress: {
        total_items: completed + needsReview + failed + queued + processing,
        queued_count: queued,
        processing_count: processing,
        completed_count: completed,
        needs_review_count: needsReview,
        failed_count: failed,
        cancelled_count: 0,
        percent: queued + processing === 0 ? 100 : 25,
        retry_eligible_count: failed,
      },
    })

    const { rerender } = render(
      <MultiPageExportPanel
        sessionId="sess-1"
        pages={[makePage(1)]}
        selectedPageIds={['page-1']}
        activeBatch={makeBatch(0, 0, 2, 0, 0)}
      />,
    )

    // Switch to completed batch with only failed items -> disabled.
    await user.selectOptions(screen.getByLabelText('Source'), 'batch_completed')
    expect(screen.getByRole('button', { name: 'Export PDF' })).toBeDisabled()
    expect(screen.getByRole('option', { name: 'Completed batch items (0)' })).toBeInTheDocument()

    // Switch to selected pages -> enabled.
    await user.selectOptions(screen.getByLabelText('Source'), 'selected_pages')
    expect(screen.getByRole('button', { name: 'Export PDF' })).toBeEnabled()

    // Switch back to batch with only queued/processing items -> disabled.
    rerender(
      <MultiPageExportPanel
        sessionId="sess-1"
        pages={[makePage(1)]}
        selectedPageIds={['page-1']}
        activeBatch={makeBatch(0, 0, 0, 1, 1)}
      />,
    )
    await user.selectOptions(screen.getByLabelText('Source'), 'batch_completed')
    expect(screen.getByRole('button', { name: 'Export PDF' })).toBeDisabled()

    // Progress update adds 1 needs_review item -> eligible per backend API-19.
    rerender(
      <MultiPageExportPanel
        sessionId="sess-1"
        pages={[makePage(1)]}
        selectedPageIds={['page-1']}
        activeBatch={makeBatch(0, 1, 0, 0, 0)}
      />,
    )
    expect(screen.getByRole('button', { name: 'Export PDF' })).toBeEnabled()
    expect(screen.getByRole('option', { name: 'Completed batch items (1)' })).toBeInTheDocument()

    // Multiple completed + review items -> enabled with combined count.
    rerender(
      <MultiPageExportPanel
        sessionId="sess-1"
        pages={[makePage(1)]}
        selectedPageIds={['page-1']}
        activeBatch={makeBatch(2, 1, 0, 0, 0)}
      />,
    )
    expect(screen.getByRole('button', { name: 'Export PDF' })).toBeEnabled()
    expect(screen.getByRole('option', { name: 'Completed batch items (3)' })).toBeInTheDocument()
  })

  it('clears stale export results on retry failure, config change, abort, and session switch (S5-R04)', async () => {
    const user = userEvent.setup()
    let rejectSecondExport: ((err: unknown) => void) | null = null
    let resolveAbortedExport: ((v: {
      export_id: string
      download_url: string
      filename: string
      format: 'pdf' | 'zip'
      size_bytes: number
      page_count: number
      skipped_items: Array<{ image_id: string; reason_code: string }>
    }) => void) | null = null
    let capturedAbortSignal: AbortSignal | undefined

    vi.mocked(exportMultipage)
      .mockResolvedValueOnce({
        export_id: 'exp-1',
        download_url: '/api/v1/sessions/sess-1/exports/exp-1',
        filename: 'first_export.pdf',
        format: 'pdf',
        size_bytes: 2048,
        page_count: 1,
        skipped_items: [],
      })
      .mockImplementationOnce(
        () =>
          new Promise((_resolve, reject) => {
            rejectSecondExport = reject
          }),
      )
      .mockResolvedValueOnce({
        export_id: 'exp-2',
        download_url: '/api/v1/sessions/sess-1/exports/exp-2',
        filename: 'second_export.pdf',
        format: 'pdf',
        size_bytes: 4096,
        page_count: 1,
        skipped_items: [],
      })
      .mockImplementationOnce((_sid, _body, signal) => {
        capturedAbortSignal = signal
        return new Promise((resolve) => {
          resolveAbortedExport = resolve
        })
      })

    const { rerender } = render(
      <MultiPageExportPanel
        sessionId="sess-1"
        pages={[makePage(1)]}
        selectedPageIds={['page-1']}
        activeBatch={null}
      />,
    )

    // 1. First export succeeds.
    await user.click(screen.getByRole('button', { name: 'Export PDF' }))
    expect(await screen.findByText('Export ready: first_export.pdf')).toBeInTheDocument()

    // 2. Starting a second export clears previous result immediately; failure keeps it cleared.
    await user.click(screen.getByRole('button', { name: 'Export PDF' }))
    expect(screen.queryByText('Export ready: first_export.pdf')).not.toBeInTheDocument()
    rejectSecondExport?.(
      new ApiClientError({
        message: 'boom',
        code: 'export_too_large',
        status: 413,
      }),
    )
    expect(await screen.findByText('Export Too Large')).toBeInTheDocument()
    expect(screen.queryByText('Export ready: first_export.pdf')).not.toBeInTheDocument()

    // 3. New export succeeds and displays the new result; changing DPI clears it.
    await user.click(screen.getByRole('button', { name: 'Export PDF' }))
    expect(await screen.findByText('Export ready: second_export.pdf')).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Resolution (DPI)'), '300')
    expect(screen.queryByText('Export ready: second_export.pdf')).not.toBeInTheDocument()

    // 4. Session switch mid-export aborts in-flight export and ignores late response.
    await user.click(screen.getByRole('button', { name: 'Export PDF' }))
    expect(capturedAbortSignal?.aborted).toBe(false)
    rerender(
      <MultiPageExportPanel
        sessionId="sess-2"
        pages={[makePage(1)]}
        selectedPageIds={['page-1']}
        activeBatch={null}
      />,
    )
    expect(capturedAbortSignal?.aborted).toBe(true)
    resolveAbortedExport?.({
      export_id: 'exp-stale',
      download_url: '/api/v1/sessions/sess-1/exports/exp-stale',
      filename: 'stale_export.pdf',
      format: 'pdf',
      size_bytes: 1024,
      page_count: 1,
      skipped_items: [],
    })
    await waitFor(() => {
      expect(screen.queryByText('Export ready: stale_export.pdf')).not.toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: 'Export PDF' })).toBeEnabled()
  })

  it('aborts and ignores an in-flight export when exportConfigKey changes and isolates newer export loading state (S5-R04-R)', async () => {
    const user = userEvent.setup()
    type ExportPayload = {
      export_id: string
      download_url: string
      filename: string
      format: 'pdf' | 'zip'
      size_bytes: number
      page_count: number
      skipped_items: Array<{ image_id: string; reason_code: string }>
    }

    let resolveConfigA: ((v: ExportPayload) => void) | null = null
    let rejectConfigB: ((err: unknown) => void) | null = null
    let resolveConfigC: ((v: ExportPayload) => void) | null = null
    let rejectObsoleteA: ((err: unknown) => void) | null = null
    let signalA: AbortSignal | undefined
    let signalB: AbortSignal | undefined
    let signalC: AbortSignal | undefined
    let signalObsoleteA: AbortSignal | undefined

    vi.mocked(exportMultipage)
      .mockImplementationOnce((_sid, _body, signal) => {
        signalA = signal
        return new Promise((resolve) => {
          resolveConfigA = resolve
        })
      })
      .mockImplementationOnce((_sid, _body, signal) => {
        signalB = signal
        return new Promise((_resolve, reject) => {
          rejectConfigB = reject
        })
      })
      .mockImplementationOnce((_sid, _body, signal) => {
        signalObsoleteA = signal
        return new Promise((_resolve, reject) => {
          rejectObsoleteA = reject
        })
      })
      .mockImplementationOnce((_sid, _body, signal) => {
        signalC = signal
        return new Promise((resolve) => {
          resolveConfigC = resolve
        })
      })

    const page1 = makePage(1)
    const page2 = makePage(2)
    const { rerender, unmount } = render(
      <MultiPageExportPanel
        sessionId="sess-1"
        pages={[page1]}
        selectedPageIds={['page-1']}
        activeBatch={null}
      />,
    )

    // 1. Start export with config A ([page1]).
    await user.click(screen.getByRole('button', { name: 'Export PDF' }))
    expect(signalA?.aborted).toBe(false)
    expect(screen.getByText('Generating export…')).toBeInTheDocument()

    // 2. Change external pages prop to config B ([page1, page2]).
    rerender(
      <MultiPageExportPanel
        sessionId="sess-1"
        pages={[page1, page2]}
        selectedPageIds={['page-1']}
        activeBatch={null}
      />,
    )

    // 3. Old request is aborted and loading state resets immediately.
    expect(signalA?.aborted).toBe(true)
    expect(screen.queryByText('Generating export…')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Export PDF' })).toBeEnabled()

    // 4. Late success from obsolete config A is ignored; no stale readiness or error.
    resolveConfigA?.({
      export_id: 'exp-stale-a',
      download_url: '/api/v1/sessions/sess-1/exports/exp-stale-a',
      filename: 'stale_config_a.pdf',
      format: 'pdf',
      size_bytes: 2048,
      page_count: 1,
      skipped_items: [],
    })
    await waitFor(() => {
      expect(screen.queryByText('Export ready: stale_config_a.pdf')).not.toBeInTheDocument()
    })
    expect(screen.queryByText('Generating export…')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    // 5. Late failure from an invalidated export also cannot display an error.
    await user.click(screen.getByRole('button', { name: 'Export PDF' }))
    expect(signalB?.aborted).toBe(false)
    rerender(
      <MultiPageExportPanel
        sessionId="sess-1"
        pages={[page1, { ...page2, rotation_deg: 90 }]}
        selectedPageIds={['page-1']}
        activeBatch={null}
      />,
    )
    expect(signalB?.aborted).toBe(true)
    rejectConfigB?.(
      new ApiClientError({
        message: 'obsolete failure',
        code: 'internal_error',
        status: 500,
      }),
    )
    await waitFor(() => {
      expect(screen.queryByText('Generating export…')).not.toBeInTheDocument()
    })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Export PDF' })).toBeEnabled()

    // 6. Start obsolete export, change config, start newer export, then settle old export:
    //    old request's catch/finally must NOT clear the newer request's loading state.
    await user.click(screen.getByRole('button', { name: 'Export PDF' }))
    expect(signalObsoleteA?.aborted).toBe(false)
    rerender(
      <MultiPageExportPanel
        sessionId="sess-1"
        pages={[page1, { ...page2, rotation_deg: 180, state_revision: 2 }]}
        selectedPageIds={['page-1']}
        activeBatch={null}
      />,
    )
    expect(signalObsoleteA?.aborted).toBe(true)

    await user.click(screen.getByRole('button', { name: 'Export PDF' }))
    expect(signalC?.aborted).toBe(false)
    expect(screen.getByText('Generating export…')).toBeInTheDocument()

    rejectObsoleteA?.(
      new ApiClientError({
        message: 'late obsolete failure',
        code: 'internal_error',
        status: 500,
      }),
    )
    await Promise.resolve()
    await Promise.resolve()
    expect(screen.getByText('Generating export…')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    resolveConfigC?.({
      export_id: 'exp-fresh-c',
      download_url: '/api/v1/sessions/sess-1/exports/exp-fresh-c',
      filename: 'fresh_config_c.pdf',
      format: 'pdf',
      size_bytes: 4096,
      page_count: 2,
      skipped_items: [],
    })
    expect(await screen.findByText('Export ready: fresh_config_c.pdf')).toBeInTheDocument()
    expect(screen.queryByText('Generating export…')).not.toBeInTheDocument()

    // 7. Unmount aborts cleanly (preserve unmount cancellation).
    unmount()
  })

  it.each([
    [422, 'no_completed_pages', 'No Completed Pages to Export'],
    [422, 'ocr_not_available', 'OCR Not Available'],
    [413, 'export_too_large', 'Export Too Large'],
    [409, 'image_processing', 'Image Currently Processing'],
    [504, 'request_timeout', 'Request Timed Out'],
  ])('maps HTTP %i %s cleanly to %s', async (status, code, expectedTitle) => {
    const user = userEvent.setup()
    vi.mocked(exportMultipage).mockRejectedValueOnce(
      new ApiClientError({
        message: code,
        code,
        status,
      }),
    )

    render(
      <MultiPageExportPanel
        sessionId="sess-1"
        pages={[makePage(1)]}
        selectedPageIds={['page-1']}
        activeBatch={null}
      />,
    )

    await user.click(screen.getByRole('button', { name: 'Export PDF' }))
    expect(await screen.findByText(expectedTitle)).toBeInTheDocument()
  })
})
