import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { UploadQueueItem } from '../../contexts/MultiPageContext'
import type { BatchStatusResponse } from '../../types/api'
import BatchQueuePanel from './BatchQueuePanel'

function makeUploadedItem(imageId: string, name: string): UploadQueueItem {
  const file = new File(['abc'], name, { type: 'image/png' })
  return {
    id: `u-${imageId}`,
    file,
    fileName: name,
    sizeBytes: file.size,
    status: 'uploaded',
    image: {
      image_id: imageId,
      width: 400,
      height: 300,
      format: 'PNG',
      preview_url: `/api/v1/sessions/s1/images/${imageId}`,
    },
    error: null,
    warning: null,
    retryable: false,
    uploadedAt: '2026-12-27T10:00:00Z',
  }
}

function makeBatch(
  status: BatchStatusResponse['status'],
): BatchStatusResponse {
  return {
    batch_id: 'batch-1',
    job_id: 'job-1',
    status,
    is_provisional: true,
    preset_name: 'Receipts',
    retried_from_batch_id: null,
    add_to_pages: false,
    progress: {
      total_items: 3,
      queued_count: status === 'processing' ? 1 : 0,
      processing_count: status === 'processing' ? 1 : 0,
      completed_count: 1,
      needs_review_count: status === 'completed_with_errors' ? 1 : 0,
      failed_count: status === 'completed_with_errors' ? 1 : 0,
      cancelled_count: 0,
      percent: status === 'processing' ? 33 : 100,
      retry_eligible_count: status === 'completed_with_errors' ? 1 : 0,
    },
    items: [
      {
        image_id: 'img-1',
        order_index: 0,
        status: 'completed',
        auto_detected: true,
        confidence: 0.94,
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
        status: status === 'processing' ? 'processing' : 'needs_review',
        auto_detected: true,
        confidence: 0.42,
        is_clipped: true,
        needs_manual_review: true,
        is_provisional: true,
        error_code: null,
        error_message: null,
        timings_ms: null,
        started_at: null,
        finished_at: null,
      },
      {
        image_id: 'img-3',
        order_index: 2,
        status: status === 'processing' ? 'queued' : 'failed',
        auto_detected: null,
        confidence: null,
        is_clipped: false,
        needs_manual_review: false,
        is_provisional: true,
        error_code: status === 'processing' ? null : 'singular_homography',
        error_message:
          status === 'processing' ? null : 'Perspective transform failed.',
        timings_ms: null,
        started_at: null,
        finished_at: null,
      },
    ],
    created_at: '2026-12-27T10:00:00Z',
    updated_at: '2026-12-27T10:00:05Z',
  }
}

describe('BatchQueuePanel', () => {
  afterEach(() => {
    cleanup()
  })

  it('submits batch scan with configured options and cancels an active batch', async () => {
    const user = userEvent.setup()
    const onSubmitBatch = vi.fn().mockResolvedValue(null)
    const onCancelBatch = vi.fn().mockResolvedValue(true)
    const activeBatch = makeBatch('processing')

    render(
      <MemoryRouter>
        <BatchQueuePanel
          sessionId="sess-1"
          uploadQueue={[makeUploadedItem('img-1', 'a.png')]}
          pages={[]}
          batches={[activeBatch]}
          activeBatch={activeBatch}
          isSubmittingBatch={false}
          isSessionClosing={false}
          pollingState="polling"
          pollingIntervalMs={1000}
          pollingBackoffSeconds={null}
          lastPollError={null}
          onSubmitBatch={onSubmitBatch}
          onCancelBatch={onCancelBatch}
          onRetryBatch={vi.fn()}
          onAddToPages={vi.fn()}
          onSelectBatch={vi.fn()}
        />
      </MemoryRouter>,
    )

    expect(screen.getByText('Updating every 1s')).toBeInTheDocument()
    expect(screen.getByText('Provisional detector')).toBeInTheDocument()
    expect(screen.getByText('Clipped')).toBeInTheDocument()

    await user.type(screen.getByLabelText('Preset label (optional)'), 'Invoices')
    await user.click(screen.getByRole('button', { name: 'Start batch scan (1)' }))
    expect(onSubmitBatch).toHaveBeenCalledWith(
      expect.objectContaining({
        imageIds: ['img-1'],
        presetName: 'Invoices',
        addToPages: true,
      }),
    )

    await user.click(screen.getByRole('button', { name: 'Cancel Batch' }))
    expect(onCancelBatch).toHaveBeenCalledWith('batch-1')
  })

  it('shows retry, add-to-pages, edit handoff link, and backoff error alert for terminal batch', async () => {
    const user = userEvent.setup()
    const onRetryBatch = vi.fn().mockResolvedValue(null)
    const onAddToPages = vi.fn().mockResolvedValue(true)
    const batch = makeBatch('completed_with_errors')

    render(
      <MemoryRouter>
        <BatchQueuePanel
          sessionId="sess-1"
          uploadQueue={[]}
          pages={[]}
          batches={[batch]}
          activeBatch={batch}
          isSubmittingBatch={false}
          isSessionClosing={false}
          pollingState="backoff"
          pollingIntervalMs={6000}
          pollingBackoffSeconds={6}
          lastPollError={{
            title: 'Too Many Requests',
            message: 'Rate limited.',
            recoveryHint: 'Wait a moment.',
            retryable: true,
            actionType: 'retry',
            correlationId: null,
            code: 'rate_limited',
          }}
          onSubmitBatch={vi.fn()}
          onCancelBatch={vi.fn()}
          onRetryBatch={onRetryBatch}
          onAddToPages={onAddToPages}
          onSelectBatch={vi.fn()}
        />
      </MemoryRouter>,
    )

    expect(
      screen.getByText('Rate-limited or disconnected — retrying in 6s'),
    ).toBeInTheDocument()
    expect(screen.getByText('Too Many Requests')).toBeInTheDocument()
    expect(screen.getByText('Perspective transform failed.')).toBeInTheDocument()

    const editLinks = screen.getAllByRole('link', { name: 'Edit in Scanner' })
    expect(editLinks[0]).toHaveAttribute('href', '/?imageId=img-1&from=batch')

    await user.click(screen.getByRole('button', { name: 'Retry Failed (1)' }))
    expect(onRetryBatch).toHaveBeenCalledWith('batch-1')

    await user.click(screen.getByRole('button', { name: 'Add to Pages (2)' }))
    expect(onAddToPages).toHaveBeenCalledWith(['img-1', 'img-2'])
  })
})
