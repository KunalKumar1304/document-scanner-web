import {
  TERMINAL_BATCH_STATUSES,
  type BatchStatusResponse,
  type PageResponse,
} from '../../types/api'
import Alert from '../ui/Alert'
import Button from '../ui/Button'
import Card from '../ui/Card'
import StatusBadge from '../ui/StatusBadge'

export interface ProcessingDashboardProps {
  pages: PageResponse[]
  activeBatch: BatchStatusResponse | null
  disabled?: boolean
  onCancelBatch: (batchId: string) => Promise<boolean>
  onRetryBatch: (batchId: string, imageIds?: string[]) => Promise<unknown>
  onNavigateToItem?: (imageId: string) => void
}

const TERMINAL_SET = new Set<string>(TERMINAL_BATCH_STATUSES)

export default function ProcessingDashboard({
  pages,
  activeBatch,
  disabled = false,
  onCancelBatch,
  onRetryBatch,
  onNavigateToItem,
}: ProcessingDashboardProps) {
  const totalPages = pages.length
  const progress = activeBatch?.progress
  const activeOrQueued = progress
    ? progress.queued_count + progress.processing_count
    : 0
  const completedCount = progress ? progress.completed_count : 0
  const needsReviewCount = progress
    ? progress.needs_review_count
    : pages.filter((p) => p.needs_manual_review).length
  const failedCount = progress ? progress.failed_count : 0
  const percent = progress ? Math.max(0, Math.min(100, progress.percent)) : 0
  const isTerminal = activeBatch ? TERMINAL_SET.has(activeBatch.status) : true

  const reviewItems = activeBatch
    ? activeBatch.items.filter(
        (item) => item.status === 'needs_review' || item.needs_manual_review,
      )
    : []
  const failedItems = activeBatch
    ? activeBatch.items.filter((item) => item.status === 'failed')
    : []

  const isEmpty = totalPages === 0 && !activeBatch

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
            Processing Dashboard
          </h2>
          <p className="mt-0.5 text-sm text-slate-600 dark:text-slate-300">
            Live summary of your document stack and active batch job.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {activeBatch && (
            <StatusBadge
              tone={
                activeBatch.status === 'completed'
                  ? 'ready'
                  : activeBatch.status === 'failed'
                    ? 'error'
                    : activeBatch.status === 'completed_with_errors' ||
                        activeBatch.status === 'cancelling'
                      ? 'not_ready'
                      : 'checking'
              }
              label={`Batch: ${activeBatch.status.replaceAll('_', ' ')}`}
            />
          )}
          <StatusBadge tone="not_ready" label="Provisional detector" />
        </div>
      </div>

      <Alert
        tone="info"
        title="Provisional boundary detector notice"
        message="Batch scanning uses the provisional classical CV detector (BLK-P6-01 open, is_provisional=True). Verify pages flagged Needs review or Failed before exporting."
      />

      {isEmpty ? (
        <p className="py-4 text-center text-sm text-slate-600 dark:text-slate-300">
          No pages or batch jobs yet. Upload images below to start processing.
        </p>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-800/70">
              <p className="text-xs font-medium text-slate-600 dark:text-slate-400">
                Total Pages
              </p>
              <p className="mt-1 text-2xl font-bold text-slate-900 dark:text-slate-100">
                {totalPages}
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-800/70">
              <p className="text-xs font-medium text-slate-600 dark:text-slate-400">
                Active / Queued
              </p>
              <p className="mt-1 text-2xl font-bold text-blue-700 dark:text-blue-300">
                {activeOrQueued}
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-800/70">
              <p className="text-xs font-medium text-slate-600 dark:text-slate-400">
                Completed
              </p>
              <p className="mt-1 text-2xl font-bold text-emerald-700 dark:text-emerald-300">
                {completedCount}
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-800/70">
              <p className="text-xs font-medium text-slate-600 dark:text-slate-400">
                Needs Review
              </p>
              <p className="mt-1 text-2xl font-bold text-amber-700 dark:text-amber-300">
                {needsReviewCount}
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-800/70">
              <p className="text-xs font-medium text-slate-600 dark:text-slate-400">
                Failed
              </p>
              <p className="mt-1 text-2xl font-bold text-red-700 dark:text-red-300">
                {failedCount}
              </p>
            </div>
          </div>

          {activeBatch && (
            <div className="space-y-3 border-t border-slate-200 pt-3 dark:border-slate-800">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600 dark:text-slate-300">
                <span aria-live="polite">
                  Overall progress: {Math.round(percent)}% (
                  {activeBatch.progress.total_items} item(s))
                </span>
                <div className="flex flex-wrap gap-2">
                  {!isTerminal && (
                    <Button
                      variant="danger"
                      size="sm"
                      disabled={
                        disabled || activeBatch.status === 'cancelling'
                      }
                      onClick={() => void onCancelBatch(activeBatch.batch_id)}
                    >
                      Cancel active batch
                    </Button>
                  )}
                  {isTerminal &&
                    activeBatch.progress.retry_eligible_count > 0 && (
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={disabled}
                        onClick={() => void onRetryBatch(activeBatch.batch_id)}
                      >
                        Retry failed ({activeBatch.progress.retry_eligible_count})
                      </Button>
                    )}
                </div>
              </div>

              <div
                className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
                role="progressbar"
                aria-label="Overall batch progress"
                aria-valuenow={Math.round(percent)}
                aria-valuemin={0}
                aria-valuemax={100}
              >
                <div
                  className="h-full rounded-full bg-blue-600 transition-all motion-reduce:transition-none dark:bg-blue-500"
                  style={{ width: `${percent}%` }}
                />
              </div>

              {(reviewItems.length > 0 || failedItems.length > 0) && (
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  {reviewItems.length > 0 && (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => onNavigateToItem?.(reviewItems[0].image_id)}
                    >
                      Jump to needs review ({reviewItems.length})
                    </Button>
                  )}
                  {failedItems.length > 0 && (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => onNavigateToItem?.(failedItems[0].image_id)}
                    >
                      Jump to failed ({failedItems.length})
                    </Button>
                  )}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </Card>
  )
}
