import type { QualityRecommendation } from '../../types/api'

export interface QualityRecommendationsProps {
  recommendations: QualityRecommendation[]
}

const PRIORITY_LABELS: Record<string, string> = {
  critical: 'Critical',
  high: 'High',
  medium: 'Medium',
  low: 'Low',
}

const PRIORITY_CLASSES: Record<string, string> = {
  critical:
    'border-red-300 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950/60 dark:text-red-100',
  high:
    'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-100',
  medium:
    'border-sky-300 bg-sky-50 text-sky-900 dark:border-sky-800 dark:bg-sky-950/60 dark:text-sky-100',
  low:
    'border-slate-300 bg-slate-50 text-slate-800 dark:border-slate-700 dark:bg-slate-900/60 dark:text-slate-200',
}

export default function QualityRecommendations({
  recommendations,
}: QualityRecommendationsProps) {
  if (recommendations.length === 0) {
    return (
      <p className="text-xs text-slate-600 dark:text-slate-300">
        No quality warnings or recommendations were triggered for this image.
      </p>
    )
  }

  return (
    <ul
      aria-label="Quality recommendations"
      className="space-y-2 text-xs"
    >
      {recommendations.map((rec) => {
        const badgeStyle =
          PRIORITY_CLASSES[rec.priority] ?? PRIORITY_CLASSES.low
        const categoryLabel =
          rec.category === 'enhancement_action'
            ? 'Optional enhancement'
            : 'Capture advice'
        return (
          <li
            key={rec.id}
            className="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 dark:border-slate-700 dark:bg-slate-800/40"
          >
            <div className="flex flex-wrap items-center gap-1.5">
              <span
                className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[11px] font-medium ${badgeStyle}`}
              >
                {PRIORITY_LABELS[rec.priority] ?? rec.priority}
              </span>
              <span className="rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[11px] text-slate-700 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200">
                {categoryLabel}
              </span>
              <span className="text-[11px] capitalize text-slate-500 dark:text-slate-400">
                {rec.dimension}
              </span>
            </div>

            <p className="mt-1.5 leading-relaxed text-slate-800 dark:text-slate-100">
              {rec.message}
            </p>

            {rec.irreversible_loss_note && (
              <p className="mt-1 text-[11px] text-amber-800 dark:text-amber-300">
                Note: {rec.irreversible_loss_note}
              </p>
            )}

            {rec.suggested_action && (
              <p className="mt-1 text-[11px] font-medium text-slate-700 dark:text-slate-200">
                Suggested action (manual only): {rec.suggested_action.label}{' '}
                <code className="rounded bg-slate-200/70 px-1 py-0.5 font-mono text-[10px] dark:bg-slate-700">
                  {rec.suggested_action.action_id}
                </code>
              </p>
            )}

            {rec.evidence_keys.length > 0 && (
              <p className="mt-1 break-words font-mono text-[10px] text-slate-500 dark:text-slate-400">
                Evidence: {rec.evidence_keys.join(', ')}
              </p>
            )}
          </li>
        )
      })}
    </ul>
  )
}
