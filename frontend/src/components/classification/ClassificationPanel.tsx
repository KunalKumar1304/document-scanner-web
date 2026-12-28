import { useEffect, useRef, useState } from 'react'
import { classifyDocumentImage } from '../../services/api'
import type { ClassifyResponse } from '../../types/api'
import {
  mapApiErrorToUserMessage,
  shouldSuppressError,
  type UserErrorMessage,
} from '../../utils/errorMessages'
import Alert from '../ui/Alert'
import Button from '../ui/Button'
import Card from '../ui/Card'
import Spinner from '../ui/Spinner'
import StatusBadge from '../ui/StatusBadge'
import ClassificationCandidates from './ClassificationCandidates'

export interface ClassificationPanelProps {
  sessionId: string
  imageId: string
  disabled?: boolean
}

export default function ClassificationPanel({
  sessionId,
  imageId,
  disabled = false,
}: ClassificationPanelProps) {
  const [result, setResult] = useState<ClassifyResponse | null>(null)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<UserErrorMessage | null>(null)

  const abortRef = useRef<AbortController | null>(null)
  const seqRef = useRef(0)

  // Cancel in-flight requests on unmount or image/session switch (stale-response guard).
  useEffect(() => {
    return () => {
      abortRef.current?.abort()
    }
  }, [sessionId, imageId])

  const runClassify = async () => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current

    setIsLoading(true)
    setError(null)

    try {
      const data = await classifyDocumentImage(
        sessionId,
        imageId,
        controller.signal,
      )
      if (seq !== seqRef.current || controller.signal.aborted) {
        return
      }
      setResult(data)
    } catch (err) {
      if (
        seq !== seqRef.current ||
        controller.signal.aborted ||
        shouldSuppressError(err)
      ) {
        return
      }
      setResult(null)
      setError(mapApiErrorToUserMessage(err))
    } finally {
      if (seq === seqRef.current) {
        setIsLoading(false)
      }
    }
  }

  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
          Document classification
        </h2>
        <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
          API-12 · Read-only
        </span>
      </div>

      <div className="mt-3">
        <Button
          variant="secondary"
          size="sm"
          onClick={() => void runClassify()}
          disabled={disabled || isLoading}
          className="w-full"
        >
          {isLoading ? 'Classifying…' : 'Classify document'}
        </Button>
      </div>

      {isLoading && (
        <div
          role="status"
          aria-live="polite"
          className="mt-3 flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300"
        >
          <Spinner size="sm" />
          <span>Running classical layout classification…</span>
        </div>
      )}

      {error && (
        <div className="mt-3">
          <Alert
            tone="error"
            title={error.title}
            message={error.message}
            recoveryHint={error.recoveryHint}
            actionLabel={error.retryable ? 'Retry' : undefined}
            onAction={error.retryable ? () => void runClassify() : undefined}
          />
        </div>
      )}

      {!isLoading && !error && !result && (
        <p className="mt-3 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
          Identify the document layout across seven classes using classical
          features only (no OCR or learned models).
        </p>
      )}

      {!isLoading && result && (
        <div className="mt-3 space-y-3" aria-live="polite">
          <div>
            <p className="text-xs text-slate-600 dark:text-slate-300">
              Predicted class
            </p>
            <p className="mt-0.5 text-base font-semibold text-slate-900 dark:text-slate-100">
              {result.label}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge
              tone={result.is_uncertain ? 'not_ready' : 'ready'}
              label={
                result.is_uncertain
                  ? 'Uncertain — review manually'
                  : 'Clear heuristic match'
              }
            />
            <StatusBadge tone="neutral" label="Provisional · Uncalibrated" />
          </div>

          <dl className="grid grid-cols-2 gap-2 text-xs">
            <div className="rounded border border-slate-200 p-2 dark:border-slate-700">
              <dt className="text-[11px] text-slate-600 dark:text-slate-400">
                Raw rule score
              </dt>
              <dd className="mt-0.5 font-mono font-medium text-slate-900 dark:text-slate-100">
                {result.classification_score.toFixed(2)}
              </dd>
            </div>
            <div className="rounded border border-slate-200 p-2 dark:border-slate-700">
              <dt className="text-[11px] text-slate-600 dark:text-slate-400">
                Heuristic estimate
              </dt>
              <dd className="mt-0.5 font-mono font-medium text-slate-900 dark:text-slate-100">
                {result.confidence_estimate.toFixed(2)} (not probability)
              </dd>
            </div>
            <div className="rounded border border-slate-200 p-2 dark:border-slate-700">
              <dt className="text-[11px] text-slate-600 dark:text-slate-400">
                Top-two margin
              </dt>
              <dd className="mt-0.5 font-mono font-medium text-slate-900 dark:text-slate-100">
                {result.margin.toFixed(2)}
              </dd>
            </div>
            <div className="rounded border border-slate-200 p-2 dark:border-slate-700">
              <dt className="text-[11px] text-slate-600 dark:text-slate-400">
                Assessed target
              </dt>
              <dd className="mt-0.5 font-medium capitalize text-slate-900 dark:text-slate-100">
                {result.target}
              </dd>
            </div>
          </dl>

          {result.is_uncertain && result.uncertainty_reasons.length > 0 && (
            <p className="rounded border border-amber-300 bg-amber-50 px-2 py-1.5 text-[11px] text-amber-950 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-100">
              Uncertainty reasons: {result.uncertainty_reasons.join(', ')}.
            </p>
          )}

          <p className="text-[11px] leading-relaxed text-slate-600 dark:text-slate-300">
            {result.provisional_note} Gates: heuristic estimate &lt;{' '}
            {result.confidence_threshold.toFixed(2)} or top-two margin &lt;{' '}
            {result.margin_threshold.toFixed(2)} flag uncertainty.
          </p>

          <div className="space-y-1.5">
            <h3 className="text-xs font-semibold text-slate-900 dark:text-slate-100">
              Top candidates
            </h3>
            <ClassificationCandidates candidates={result.top_k} />
          </div>
        </div>
      )}
    </Card>
  )
}
