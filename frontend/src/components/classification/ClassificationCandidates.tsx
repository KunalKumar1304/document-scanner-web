import type { ClassificationCandidate } from '../../types/api'

export interface ClassificationCandidatesProps {
  candidates: ClassificationCandidate[]
}

export default function ClassificationCandidates({
  candidates,
}: ClassificationCandidatesProps) {
  if (candidates.length === 0) {
    return (
      <p className="text-xs text-slate-600 dark:text-slate-300">
        No ranked candidate classes were returned.
      </p>
    )
  }

  return (
    <ol
      aria-label="Top-K classification candidates"
      className="space-y-2 text-xs"
    >
      {candidates.map((cand) => (
        <li
          key={`${cand.rank}-${cand.label}`}
          className="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 dark:border-slate-700 dark:bg-slate-800/40"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium text-slate-900 dark:text-slate-100">
              #{cand.rank} {cand.label}
            </span>
            <span className="font-mono text-[11px] text-slate-700 dark:text-slate-200">
              Score: {cand.classification_score.toFixed(2)}
            </span>
          </div>

          <div
            className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"
            aria-hidden="true"
          >
            <div
              className="h-full rounded-full bg-slate-600 dark:bg-slate-300"
              style={{
                width: `${Math.max(0, Math.min(100, Math.round(cand.classification_score * 100)))}%`,
              }}
            />
          </div>

          <p className="mt-1.5 text-[11px] leading-relaxed text-slate-600 dark:text-slate-300">
            {cand.evidence_summary}
          </p>

          {cand.contributions.length > 0 && (
            <details className="mt-1.5">
              <summary className="cursor-pointer select-none text-[11px] font-medium text-slate-700 hover:underline focus:outline-none focus:ring-2 focus:ring-sky-500 dark:text-slate-200">
                View rule contributions ({cand.contributions.length})
              </summary>
              <ul className="mt-1 space-y-1 border-t border-slate-200 pt-1.5 text-[11px] dark:border-slate-700">
                {cand.contributions.map((c) => (
                  <li key={c.rule_id} className="text-slate-600 dark:text-slate-300">
                    <span className="font-mono text-[10px] text-slate-800 dark:text-slate-100">
                      {c.rule_id}
                    </span>{' '}
                    ({c.contribution >= 0 ? '+' : ''}
                    {c.contribution.toFixed(3)}): {c.explanation}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </li>
      ))}
    </ol>
  )
}
