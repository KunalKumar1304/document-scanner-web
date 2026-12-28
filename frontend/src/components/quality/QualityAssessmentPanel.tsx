import { useEffect, useRef, useState } from 'react'
import { assessImageQuality } from '../../services/api'
import {
  QUALITY_TARGETS,
  type QualityAssessResponse,
  type QualityTarget,
} from '../../types/api'
import {
  mapApiErrorToUserMessage,
  shouldSuppressError,
  type UserErrorMessage,
} from '../../utils/errorMessages'
import Alert from '../ui/Alert'
import Button from '../ui/Button'
import Card from '../ui/Card'
import Spinner from '../ui/Spinner'
import QualityRecommendations from './QualityRecommendations'
import QualityScoreBadge from './QualityScoreBadge'

export interface QualityAssessmentPanelProps {
  sessionId: string
  imageId: string
  hasScan: boolean
  disabled?: boolean
}

function formatSubScore(value: number | null): string {
  return value === null ? 'Unavailable' : `${Math.round(value * 100)}%`
}

export default function QualityAssessmentPanel({
  sessionId,
  imageId,
  hasScan,
  disabled = false,
}: QualityAssessmentPanelProps) {
  const [target, setTarget] = useState<QualityTarget>(
    hasScan ? 'warped' : 'original',
  )
  const [result, setResult] = useState<QualityAssessResponse | null>(null)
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

  const runAssessment = async (requestedTarget: QualityTarget) => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current

    setIsLoading(true)
    setError(null)

    try {
      const data = await assessImageQuality(
        sessionId,
        imageId,
        requestedTarget,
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

  const handleTargetChange = (next: QualityTarget) => {
    abortRef.current?.abort()
    seqRef.current += 1
    setIsLoading(false)
    setTarget(next)
    setError(null)
    setResult(null)
  }

  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
          Quality assessment
        </h2>
        <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
          API-11 · Read-only
        </span>
      </div>

      <fieldset className="mt-3" disabled={disabled || isLoading}>
        <legend className="text-xs font-medium text-slate-700 dark:text-slate-300">
          Target image
        </legend>
        <div className="mt-1.5 flex gap-2">
          {QUALITY_TARGETS.map((option) => (
            <label
              key={option}
              className={`flex flex-1 cursor-pointer items-center justify-center rounded-md border px-2.5 py-1.5 text-xs font-medium transition-colors focus-within:ring-2 focus-within:ring-sky-500 ${
                target === option
                  ? 'border-sky-600 bg-sky-50 text-sky-900 dark:border-sky-500 dark:bg-sky-950/60 dark:text-sky-100'
                  : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800'
              }`}
            >
              <input
                type="radio"
                name={`quality-target-${imageId}`}
                value={option}
                checked={target === option}
                onChange={() => handleTargetChange(option)}
                className="sr-only"
              />
              <span>{option === 'warped' ? 'Warped' : 'Original'}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <div className="mt-3">
        <Button
          variant="secondary"
          size="sm"
          onClick={() => void runAssessment(target)}
          disabled={disabled || isLoading}
          className="w-full"
        >
          {isLoading ? 'Assessing quality…' : 'Assess quality'}
        </Button>
      </div>

      {isLoading && (
        <div
          role="status"
          aria-live="polite"
          className="mt-3 flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300"
        >
          <Spinner size="sm" />
          <span>Analyzing {target} image quality…</span>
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
            onAction={
              error.retryable ? () => void runAssessment(target) : undefined
            }
          />
        </div>
      )}

      {!isLoading && !error && !result && (
        <p className="mt-3 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
          Run quality assessment to inspect sharpness, brightness, glare,
          contrast, and provisional recommendations without modifying your
          image.
        </p>
      )}

      {!isLoading && result && (
        <div className="mt-3 space-y-3" aria-live="polite">
          <QualityScoreBadge
            score={result.score}
            tier={result.tier}
            isProvisional={result.is_provisional}
            isCalibrated={result.is_calibrated}
          />

          <p className="text-[11px] text-slate-600 dark:text-slate-300">
            Assessed target:{' '}
            <strong className="capitalize">{result.target}</strong> (
            {result.width} × {result.height} px). Scores use provisional,
            uncalibrated thresholds ({result.calibration_status}).
          </p>

          {result.is_indeterminate && result.indeterminate_reasons.length > 0 && (
            <p className="rounded border border-slate-300 bg-slate-50 px-2 py-1.5 text-[11px] text-slate-700 dark:border-slate-700 dark:bg-slate-800/50 dark:text-slate-200">
              Indeterminate score: {result.indeterminate_reasons.join(', ')}.
            </p>
          )}

          {result.applied_caps.length > 0 && (
            <div className="rounded border border-amber-300 bg-amber-50 p-2 text-[11px] text-amber-950 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-100">
              <p className="font-semibold">Score caps applied</p>
              <ul className="mt-1 list-inside list-disc space-y-0.5">
                {result.applied_caps.map((cap) => (
                  <li key={cap.code}>
                    {cap.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <dl className="space-y-2 text-xs">
            {(
              [
                {
                  key: 'blur',
                  label: 'Blur / sharpness',
                  score: result.sub_scores.blur,
                  detail: `${result.blur.tier} · LapVar ${result.blur.laplacian_variance.toFixed(1)}`,
                  warn: result.blur.warning,
                },
                {
                  key: 'brightness',
                  label: 'Brightness',
                  score: result.sub_scores.brightness,
                  detail: `${result.brightness.classification} · mean ${result.brightness.mean.toFixed(1)} · tile std ${result.brightness.local_mean_std.toFixed(1)}`,
                  warn: result.brightness.warning,
                },
                {
                  key: 'overexposure',
                  label: 'Overexposure / glare',
                  score: result.sub_scores.overexposure,
                  detail: `${result.overexposure.classification} · sat ${result.overexposure.saturated_percent.toFixed(1)}% · glare clusters ${result.overexposure.localized_glare_cluster_count}`,
                  warn: result.overexposure.warning,
                },
                {
                  key: 'contrast',
                  label: 'Contrast',
                  score: result.sub_scores.contrast,
                  detail: `${result.contrast.classification} · RMS ${result.contrast.rms_contrast.toFixed(1)} · DR ${result.contrast.dynamic_range.toFixed(1)}`,
                  warn: result.contrast.warning,
                },
              ] as const
            ).map((item) => (
              <div
                key={item.key}
                className="rounded-md border border-slate-200 p-2 dark:border-slate-700"
              >
                <div className="flex items-center justify-between gap-2">
                  <dt className="font-medium text-slate-800 dark:text-slate-100">
                    {item.label}
                    {item.warn ? ' (Warning)' : ''}
                  </dt>
                  <dd className="font-mono text-[11px] text-slate-700 dark:text-slate-200">
                    {formatSubScore(item.score)}
                  </dd>
                </div>
                {item.score !== null && (
                  <div
                    className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"
                    aria-hidden="true"
                  >
                    <div
                      className={`h-full rounded-full ${
                        item.warn
                          ? 'bg-amber-600 dark:bg-amber-400'
                          : 'bg-sky-600 dark:bg-sky-400'
                      }`}
                      style={{
                        width: `${Math.max(0, Math.min(100, Math.round(item.score * 100)))}%`,
                      }}
                    />
                  </div>
                )}
                <p className="mt-1 text-[11px] text-slate-600 dark:text-slate-300">
                  {item.detail}
                </p>
              </div>
            ))}
          </dl>

          <div className="space-y-1.5">
            <h3 className="text-xs font-semibold text-slate-900 dark:text-slate-100">
              Recommendations ({result.recommendations.length})
            </h3>
            <QualityRecommendations recommendations={result.recommendations} />
          </div>
        </div>
      )}
    </Card>
  )
}
