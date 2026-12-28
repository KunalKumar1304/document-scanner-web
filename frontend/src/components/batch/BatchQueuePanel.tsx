import { useMemo, useState } from 'react'
import { Link } from 'react-router'
import type {
  PollingStatus,
  SubmitBatchOptions,
  UploadQueueItem,
} from '../../contexts/MultiPageContext'
import { buildThumbnailUrl } from '../../services/api'
import {
  ASPECT_MODES,
  ENHANCE_MODES,
  TERMINAL_BATCH_STATUSES,
  type AspectMode,
  type BatchItemStatus,
  type BatchStatus,
  type BatchStatusResponse,
  type EnhanceMode,
  type PageResponse,
} from '../../types/api'
import type { UserErrorMessage } from '../../utils/errorMessages'
import Alert from '../ui/Alert'
import Button from '../ui/Button'
import Card from '../ui/Card'
import StatusBadge, { type StatusBadgeTone } from '../ui/StatusBadge'

export interface BatchQueuePanelProps {
  sessionId: string | null
  uploadQueue: UploadQueueItem[]
  pages: PageResponse[]
  batches: BatchStatusResponse[]
  activeBatch: BatchStatusResponse | null
  isSubmittingBatch: boolean
  isSessionClosing: boolean
  pollingState: PollingStatus
  pollingIntervalMs: number | null
  pollingBackoffSeconds: number | null
  lastPollError: UserErrorMessage | null
  onSubmitBatch: (options: SubmitBatchOptions) => Promise<unknown>
  onCancelBatch: (batchId: string) => Promise<boolean>
  onRetryBatch: (batchId: string, imageIds?: string[]) => Promise<unknown>
  onAddToPages: (imageIds: string[]) => Promise<boolean>
  onSelectBatch: (batchId: string) => void
}

const TERMINAL_SET = new Set<string>(TERMINAL_BATCH_STATUSES)

const ASPECT_LABELS: Record<AspectMode, string> = {
  auto: 'Auto',
  a4: 'A4',
  letter: 'Letter',
}

const ENHANCE_LABELS: Record<EnhanceMode, string> = {
  original: 'Original',
  colour: 'Colour',
  grayscale: 'Grayscale',
  otsu: 'Otsu',
  adaptive_threshold: 'Adaptive',
}

function getBatchTone(status: BatchStatus): StatusBadgeTone {
  switch (status) {
    case 'completed':
      return 'ready'
    case 'completed_with_errors':
      return 'not_ready'
    case 'failed':
      return 'error'
    case 'cancelled':
      return 'neutral'
    case 'cancelling':
      return 'not_ready'
    case 'queued':
    case 'processing':
      return 'checking'
  }
}

function getBatchLabel(status: BatchStatus): string {
  switch (status) {
    case 'queued':
      return 'Queued'
    case 'processing':
      return 'Processing'
    case 'cancelling':
      return 'Cancelling'
    case 'completed':
      return 'Completed'
    case 'completed_with_errors':
      return 'Completed with errors'
    case 'failed':
      return 'Failed'
    case 'cancelled':
      return 'Cancelled'
  }
}

function getItemTone(status: BatchItemStatus): StatusBadgeTone {
  switch (status) {
    case 'completed':
      return 'ready'
    case 'needs_review':
      return 'not_ready'
    case 'failed':
      return 'error'
    case 'cancelled':
      return 'neutral'
    case 'queued':
    case 'processing':
      return 'checking'
  }
}

function getItemLabel(status: BatchItemStatus): string {
  switch (status) {
    case 'queued':
      return 'Queued'
    case 'processing':
      return 'Processing'
    case 'completed':
      return 'Completed'
    case 'needs_review':
      return 'Needs review'
    case 'failed':
      return 'Failed'
    case 'cancelled':
      return 'Cancelled'
  }
}

function getPollingLabel(
  pollingState: PollingStatus,
  intervalMs: number | null,
  backoffSeconds: number | null,
): string | null {
  if (pollingState === 'paused_hidden') {
    return 'Polling paused while tab is hidden'
  }
  if (pollingState === 'backoff') {
    return backoffSeconds !== null
      ? `Rate-limited or disconnected — retrying in ${backoffSeconds}s`
      : 'Backing off before next status poll'
  }
  if (pollingState === 'polling') {
    const sec = intervalMs !== null ? Math.max(1, Math.round(intervalMs / 1000)) : 1
    return `Updating every ${sec}s`
  }
  return null
}

export default function BatchQueuePanel({
  sessionId,
  uploadQueue,
  pages,
  batches,
  activeBatch,
  isSubmittingBatch,
  isSessionClosing,
  pollingState,
  pollingIntervalMs,
  pollingBackoffSeconds,
  lastPollError,
  onSubmitBatch,
  onCancelBatch,
  onRetryBatch,
  onAddToPages,
  onSelectBatch,
}: BatchQueuePanelProps) {
  const [presetName, setPresetName] = useState('')
  const [aspectMode, setAspectMode] = useState<AspectMode>('auto')
  const [autoAlign, setAutoAlign] = useState(false)
  const [enhanceMode, setEnhanceMode] = useState<EnhanceMode>('colour')
  const [addToPages, setAddToPages] = useState(true)

  const uploadedImages = useMemo(
    () =>
      uploadQueue
        .filter((item) => item.status === 'uploaded' && item.image !== null)
        .map((item) => ({
          imageId: item.image!.image_id,
          fileName: item.fileName,
        })),
    [uploadQueue],
  )

  const existingPageImageIds = useMemo(
    () => new Set(pages.map((p) => p.image_id)),
    [pages],
  )

  const addableBatchImageIds = useMemo(() => {
    if (!activeBatch) {
      return []
    }
    return activeBatch.items
      .filter(
        (item) =>
          (item.status === 'completed' || item.status === 'needs_review') &&
          !existingPageImageIds.has(item.image_id),
      )
      .map((item) => item.image_id)
  }, [activeBatch, existingPageImageIds])

  const handleSubmit = async () => {
    if (uploadedImages.length === 0 || isSessionClosing || isSubmittingBatch) {
      return
    }
    await onSubmitBatch({
      imageIds: uploadedImages.map((img) => img.imageId),
      scanConfig: {
        aspect_mode: aspectMode,
        auto_align: autoAlign,
        trim_margin_px: 0,
        rotation_deg: 0,
      },
      enhanceConfig: {
        mode: enhanceMode,
      },
      addToPages,
      presetName: presetName.trim() || null,
    })
  }

  const isTerminal = activeBatch ? TERMINAL_SET.has(activeBatch.status) : true
  const pollingLabel = getPollingLabel(
    pollingState,
    pollingIntervalMs,
    pollingBackoffSeconds,
  )

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
              Batch processing queue
            </h2>
            <p className="mt-0.5 text-sm text-slate-600 dark:text-slate-300">
              Scan uploaded images sequentially with isolated per-document error
              handling.
            </p>
          </div>
          <Button
            variant="primary"
            disabled={
              uploadedImages.length === 0 || isSessionClosing || isSubmittingBatch
            }
            isLoading={isSubmittingBatch}
            loadingLabel="Submitting…"
            onClick={() => void handleSubmit()}
          >
            Start batch scan ({uploadedImages.length})
          </Button>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 border-t border-slate-200 pt-4 sm:grid-cols-2 lg:grid-cols-4 dark:border-slate-800">
          <div className="space-y-1">
            <label
              htmlFor="batch-preset-name"
              className="block text-xs font-medium text-slate-700 dark:text-slate-300"
            >
              Preset label (optional)
            </label>
            <input
              id="batch-preset-name"
              type="text"
              maxLength={64}
              value={presetName}
              onChange={(e) => setPresetName(e.target.value)}
              placeholder="e.g. Clean Colour"
              disabled={isSessionClosing}
              className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100 dark:focus-visible:outline-blue-400"
            />
          </div>

          <div className="space-y-1">
            <label
              htmlFor="batch-aspect-mode"
              className="block text-xs font-medium text-slate-700 dark:text-slate-300"
            >
              Aspect mode
            </label>
            <select
              id="batch-aspect-mode"
              value={aspectMode}
              onChange={(e) => setAspectMode(e.target.value as AspectMode)}
              disabled={isSessionClosing}
              className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100 dark:focus-visible:outline-blue-400"
            >
              {ASPECT_MODES.map((mode) => (
                <option key={mode} value={mode}>
                  {ASPECT_LABELS[mode]}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label
              htmlFor="batch-enhance-mode"
              className="block text-xs font-medium text-slate-700 dark:text-slate-300"
            >
              Enhancement mode
            </label>
            <select
              id="batch-enhance-mode"
              value={enhanceMode}
              onChange={(e) => setEnhanceMode(e.target.value as EnhanceMode)}
              disabled={isSessionClosing}
              className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100 dark:focus-visible:outline-blue-400"
            >
              {ENHANCE_MODES.map((mode) => (
                <option key={mode} value={mode}>
                  {ENHANCE_LABELS[mode]}
                </option>
              ))}
            </select>
          </div>

          <div className="flex flex-col justify-end gap-2 pb-1">
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-700 dark:text-slate-200">
              <input
                type="checkbox"
                checked={autoAlign}
                onChange={(e) => setAutoAlign(e.target.checked)}
                disabled={isSessionClosing}
                className="h-4 w-4 rounded border-slate-300 text-blue-600 focus-visible:outline-2 focus-visible:outline-blue-600"
              />
              Auto-align pages
            </label>
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-700 dark:text-slate-200">
              <input
                type="checkbox"
                checked={addToPages}
                onChange={(e) => setAddToPages(e.target.checked)}
                disabled={isSessionClosing}
                className="h-4 w-4 rounded border-slate-300 text-blue-600 focus-visible:outline-2 focus-visible:outline-blue-600"
              />
              Add completed items to pages
            </label>
          </div>
        </div>
      </Card>

      {lastPollError && (
        <Alert
          tone={pollingState === 'backoff' ? 'warning' : 'error'}
          title={lastPollError.title}
          message={lastPollError.message}
          recoveryHint={lastPollError.recoveryHint}
          correlationId={lastPollError.correlationId}
        />
      )}

      {!activeBatch ? (
        <Card className="text-center text-sm text-slate-600 dark:text-slate-300">
          No batch jobs submitted in this session yet. Upload images above and
          choose <span className="font-medium">Start batch scan</span>.
        </Card>
      ) : (
        <Card>
          {batches.length > 1 && (
            <div className="mb-4 flex flex-wrap items-center gap-2 border-b border-slate-200 pb-3 dark:border-slate-800">
              <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
                Batches:
              </span>
              {batches.map((b, idx) => (
                <button
                  key={b.batch_id}
                  type="button"
                  onClick={() => onSelectBatch(b.batch_id)}
                  className={
                    b.batch_id === activeBatch.batch_id
                      ? 'min-h-9 rounded-full bg-blue-600 px-3 text-xs font-semibold text-white'
                      : 'min-h-9 rounded-full border border-slate-300 px-3 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-800'
                  }
                >
                  {b.preset_name || `Batch ${batches.length - idx}`} (
                  {getBatchLabel(b.status)})
                </button>
              ))}
            </div>
          )}

          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                  {activeBatch.preset_name || 'Batch scan'}
                </h3>
                <StatusBadge
                  tone={getBatchTone(activeBatch.status)}
                  label={getBatchLabel(activeBatch.status)}
                />
                {activeBatch.is_provisional && (
                  <StatusBadge tone="not_ready" label="Provisional detector" />
                )}
              </div>
              <p className="text-xs text-slate-600 dark:text-slate-400">
                {activeBatch.progress.percent.toFixed(0)}% complete ·{' '}
                {activeBatch.progress.total_items} item(s)
                {pollingLabel && (
                  <>
                    {' '}
                    · <span aria-live="polite">{pollingLabel}</span>
                  </>
                )}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {!isTerminal && (
                <Button
                  variant="danger"
                  size="sm"
                  disabled={
                    isSessionClosing || activeBatch.status === 'cancelling'
                  }
                  onClick={() => void onCancelBatch(activeBatch.batch_id)}
                >
                  Cancel Batch
                </Button>
              )}
              {isTerminal && activeBatch.progress.retry_eligible_count > 0 && (
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={isSessionClosing || isSubmittingBatch}
                  onClick={() => void onRetryBatch(activeBatch.batch_id)}
                >
                  Retry Failed ({activeBatch.progress.retry_eligible_count})
                </Button>
              )}
              {addableBatchImageIds.length > 0 && (
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={isSessionClosing}
                  onClick={() => void onAddToPages(addableBatchImageIds)}
                >
                  Add to Pages ({addableBatchImageIds.length})
                </Button>
              )}
            </div>
          </div>

          <div
            className="mt-4 h-2.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
            role="progressbar"
            aria-label="Batch processing progress"
            aria-valuenow={Math.round(activeBatch.progress.percent)}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div
              className="h-full rounded-full bg-blue-600 transition-all motion-reduce:transition-none dark:bg-blue-500"
              style={{
                width: `${Math.max(0, Math.min(100, activeBatch.progress.percent))}%`,
              }}
            />
          </div>

          <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600 dark:text-slate-300">
            <span>Queued: {activeBatch.progress.queued_count}</span>
            <span>Processing: {activeBatch.progress.processing_count}</span>
            <span>Completed: {activeBatch.progress.completed_count}</span>
            <span>Needs review: {activeBatch.progress.needs_review_count}</span>
            <span>Failed: {activeBatch.progress.failed_count}</span>
            <span>Cancelled: {activeBatch.progress.cancelled_count}</span>
          </div>

          <ul
            className="mt-4 divide-y divide-slate-200 border-t border-slate-200 dark:divide-slate-800 dark:border-slate-800"
            aria-label="Batch items"
          >
            {activeBatch.items.map((item) => {
              const canEdit =
                item.status === 'completed' ||
                item.status === 'needs_review' ||
                item.status === 'failed'
              return (
                <li
                  key={item.image_id}
                  className="flex flex-wrap items-center gap-3 py-3 text-sm"
                >
                  {sessionId && (
                    <img
                      src={buildThumbnailUrl(sessionId, item.image_id, 0, 0)}
                      alt={`Page ${item.order_index + 1} thumbnail`}
                      loading="lazy"
                      className="h-14 w-12 shrink-0 rounded border border-slate-200 bg-slate-100 object-cover dark:border-slate-700 dark:bg-slate-800"
                    />
                  )}

                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium text-slate-900 dark:text-slate-100">
                        Item {item.order_index + 1}
                      </span>
                      <StatusBadge
                        tone={getItemTone(item.status)}
                        label={getItemLabel(item.status)}
                      />
                      {item.is_clipped && (
                        <StatusBadge tone="not_ready" label="Clipped" />
                      )}
                      {item.needs_manual_review &&
                        item.status !== 'needs_review' && (
                          <StatusBadge tone="not_ready" label="Review needed" />
                        )}
                      {item.is_provisional && (
                        <span className="text-xs text-slate-500 dark:text-slate-400">
                          Provisional
                        </span>
                      )}
                    </div>

                    {item.confidence !== null && (
                      <p className="text-xs text-slate-600 dark:text-slate-400">
                        Confidence: {(item.confidence * 100).toFixed(0)}%
                      </p>
                    )}
                    {item.error_message && (
                      <p className="text-xs text-red-700 dark:text-red-300">
                        {item.error_message}
                      </p>
                    )}
                  </div>

                  {canEdit && (
                    <div className="flex shrink-0 items-center gap-2">
                      <Link
                        to={`/?imageId=${encodeURIComponent(item.image_id)}&from=batch`}
                        className="inline-flex min-h-11 items-center rounded-lg border border-slate-300 bg-white px-3 text-xs font-medium text-slate-800 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700 dark:focus-visible:outline-blue-400"
                      >
                        Edit in Scanner
                      </Link>
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        </Card>
      )}
    </div>
  )
}
