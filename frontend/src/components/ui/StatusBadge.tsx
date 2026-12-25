import { cn } from '../../utils/cn'

export type StatusBadgeTone =
  | 'connected'
  | 'ready'
  | 'not_ready'
  | 'unavailable'
  | 'checking'
  | 'error'
  | 'neutral'

export interface StatusBadgeProps {
  tone: StatusBadgeTone
  label: string
  className?: string
}

const TONE_CLASSES: Record<StatusBadgeTone, string> = {
  connected:
    'border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/70 dark:text-emerald-200',
  ready:
    'border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/70 dark:text-emerald-200',
  not_ready:
    'border-amber-300 bg-amber-50 text-amber-950 dark:border-amber-700 dark:bg-amber-950/70 dark:text-amber-200',
  unavailable:
    'border-red-300 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950/70 dark:text-red-200',
  error:
    'border-red-300 bg-red-50 text-red-900 dark:border-red-800 dark:bg-red-950/70 dark:text-red-200',
  checking:
    'border-slate-300 bg-slate-100 text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200',
  neutral:
    'border-slate-300 bg-slate-100 text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200',
}

const DOT_CLASSES: Record<StatusBadgeTone, string> = {
  connected: 'bg-emerald-600 dark:bg-emerald-400',
  ready: 'bg-emerald-600 dark:bg-emerald-400',
  not_ready: 'bg-amber-600 dark:bg-amber-400',
  unavailable: 'bg-red-600 dark:bg-red-400',
  error: 'bg-red-600 dark:bg-red-400',
  checking: 'bg-slate-500 dark:bg-slate-400 motion-safe:animate-pulse',
  neutral: 'bg-slate-500 dark:bg-slate-400',
}

/**
 * Accessible status pill pairing color with explicit text label (never color-only).
 */
export default function StatusBadge({
  tone,
  label,
  className,
}: StatusBadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-semibold leading-tight',
        TONE_CLASSES[tone],
        className,
      )}
    >
      <span
        aria-hidden="true"
        className={cn('h-2 w-2 shrink-0 rounded-full', DOT_CLASSES[tone])}
      />
      <span>{label}</span>
    </span>
  )
}
