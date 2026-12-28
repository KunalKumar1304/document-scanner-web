import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { BatchStatusResponse, PageResponse } from '../../types/api'
import ProcessingDashboard from './ProcessingDashboard'

function makePage(idx: number, needsReview = false): PageResponse {
  return {
    page_id: `p-${idx}`,
    image_id: `i-${idx}`,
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
    detection_confidence: 0.8,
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

function makeBatch(
  status: BatchStatusResponse['status'],
): BatchStatusResponse {
  return {
    batch_id: 'b-dash',
    job_id: 'j-dash',
    status,
    is_provisional: true,
    preset_name: 'Dash Test',
    retried_from_batch_id: null,
    add_to_pages: true,
    progress: {
      total_items: 5,
      queued_count: status === 'processing' ? 1 : 0,
      processing_count: status === 'processing' ? 1 : 0,
      completed_count: 1,
      needs_review_count: 1,
      failed_count: 1,
      cancelled_count: 0,
      percent: 60,
      retry_eligible_count: status === 'completed_with_errors' ? 1 : 0,
    },
    items: [
      {
        image_id: 'img-ok',
        order_index: 0,
        status: 'completed',
        auto_detected: true,
        confidence: 0.9,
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
        image_id: 'img-rev',
        order_index: 1,
        status: 'needs_review',
        auto_detected: true,
        confidence: 0.4,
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
        image_id: 'img-fail',
        order_index: 2,
        status: 'failed',
        auto_detected: null,
        confidence: null,
        is_clipped: false,
        needs_manual_review: false,
        is_provisional: true,
        error_code: 'singular_homography',
        error_message: 'Bad corners.',
        timings_ms: null,
        started_at: null,
        finished_at: null,
      },
    ],
    created_at: '2026-12-27T10:00:00Z',
    updated_at: '2026-12-27T10:00:01Z',
  }
}

describe('ProcessingDashboard', () => {
  afterEach(() => {
    cleanup()
  })

  it('renders empty state and provisional detector disclaimer without Phase 9 badges', () => {
    render(
      <ProcessingDashboard
        pages={[]}
        activeBatch={null}
        onCancelBatch={vi.fn().mockResolvedValue(true)}
        onRetryBatch={vi.fn().mockResolvedValue(null)}
      />,
    )

    expect(
      screen.getByText(/No pages or batch jobs yet/i),
    ).toBeInTheDocument()
    expect(screen.getByText('Provisional detector')).toBeInTheDocument()
    expect(
      screen.getByText(/BLK-P6-01 open/i),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Document Type/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/Blur Score/i)).not.toBeInTheDocument()
  })

  it('renders summary counters, progress bar, cancel/retry shortcuts, and quick navigation', async () => {
    const user = userEvent.setup()
    const onCancel = vi.fn().mockResolvedValue(true)
    const onRetry = vi.fn().mockResolvedValue(null)
    const onNavigate = vi.fn()

    const { rerender } = render(
      <ProcessingDashboard
        pages={[makePage(0), makePage(1, true)]}
        activeBatch={makeBatch('processing')}
        onCancelBatch={onCancel}
        onRetryBatch={onRetry}
        onNavigateToItem={onNavigate}
      />,
    )

    expect(screen.getByText('Total Pages')).toBeInTheDocument()
    expect(screen.getByText('Active / Queued')).toBeInTheDocument()
    expect(screen.getByText('Overall progress: 60% (5 item(s))')).toBeInTheDocument()
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '60')

    await user.click(screen.getByRole('button', { name: 'Cancel active batch' }))
    expect(onCancel).toHaveBeenCalledWith('b-dash')

    await user.click(screen.getByRole('button', { name: 'Jump to needs review (1)' }))
    expect(onNavigate).toHaveBeenCalledWith('img-rev')

    await user.click(screen.getByRole('button', { name: 'Jump to failed (1)' }))
    expect(onNavigate).toHaveBeenCalledWith('img-fail')

    rerender(
      <ProcessingDashboard
        pages={[makePage(0)]}
        activeBatch={makeBatch('completed_with_errors')}
        onCancelBatch={onCancel}
        onRetryBatch={onRetry}
        onNavigateToItem={onNavigate}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Retry failed (1)' }))
    expect(onRetry).toHaveBeenCalledWith('b-dash')
  })
})
