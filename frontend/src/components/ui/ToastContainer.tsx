import {
  useNotifications,
  type NotificationItem,
  type NotificationTone,
} from '../../contexts/NotificationContext'
import { cn } from '../../utils/cn'

const TONE_CLASSES: Record<NotificationTone, string> = {
  info: 'border-blue-200 bg-white text-slate-900 dark:border-blue-800 dark:bg-slate-900 dark:text-slate-100',
  success:
    'border-emerald-200 bg-white text-slate-900 dark:border-emerald-800 dark:bg-slate-900 dark:text-slate-100',
  warning:
    'border-amber-300 bg-amber-50 text-amber-950 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100',
  error:
    'border-red-300 bg-red-50 text-red-950 dark:border-red-800 dark:bg-red-950 dark:text-red-100',
}

const ACCENT_BAR_CLASSES: Record<NotificationTone, string> = {
  info: 'bg-blue-600 dark:bg-blue-400',
  success: 'bg-emerald-600 dark:bg-emerald-400',
  warning: 'bg-amber-600 dark:bg-amber-400',
  error: 'bg-red-600 dark:bg-red-400',
}

interface ToastCardProps {
  item: NotificationItem
  onDismiss: (id: string) => void
  onPause: (id: string) => void
  onResume: (id: string) => void
}

function ToastCard({ item, onDismiss, onPause, onResume }: ToastCardProps) {
  return (
    <div
      className={cn(
        'pointer-events-auto relative overflow-hidden rounded-lg border shadow-lg',
        TONE_CLASSES[item.tone],
      )}
      onMouseEnter={() => onPause(item.id)}
      onMouseLeave={() => onResume(item.id)}
      onFocus={() => onPause(item.id)}
      onBlur={() => onResume(item.id)}
    >
      <span
        aria-hidden="true"
        className={cn(
          'absolute inset-y-0 left-0 w-1',
          ACCENT_BAR_CLASSES[item.tone],
        )}
      />
      <div className="flex items-start gap-2 py-3 pr-2 pl-4">
        <div className="min-w-0 flex-1 text-sm">
          <p className="font-semibold">{item.title}</p>
          <p className="mt-0.5 break-words text-xs opacity-90">{item.message}</p>
          {item.correlationId && (
            <p className="mt-1 break-all font-mono text-[11px] opacity-80">
              Ref: {item.correlationId}
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={() => onDismiss(item.id)}
          aria-label={`Dismiss notification: ${item.title}`}
          className="inline-flex min-h-11 min-w-11 shrink-0 cursor-pointer items-center justify-center rounded-md transition-colors hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:hover:bg-white/10 dark:focus-visible:outline-blue-400"
        >
          <svg
            viewBox="0 0 20 20"
            fill="currentColor"
            className="h-4 w-4"
            aria-hidden="true"
            focusable="false"
          >
            <path d="M6.28 5.22a.75.75 0 0 0-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 1 0 1.06 1.06L10 11.06l3.72 3.72a.75.75 0 1 0 1.06-1.06L11.06 10l3.72-3.72a.75.75 0 0 0-1.06-1.06L10 8.94 6.28 5.22Z" />
          </svg>
        </button>
      </div>
    </div>
  )
}

/**
 * Renders notifications in two separate sibling, non-nested live regions:
 * - Polite status region (`role="status"`) for info/success toasts.
 * - Assertive alert region (`role="alert"`) for warning/error toasts.
 * Never nests `role="alert"` inside `aria-live="polite"` or adds redundant `aria-live`.
 */
export default function ToastContainer() {
  const { notifications, dismiss, pauseAutoDismiss, resumeAutoDismiss } =
    useNotifications()

  const statusItems = notifications.filter(
    (item) => item.tone === 'info' || item.tone === 'success',
  )
  const alertItems = notifications.filter(
    (item) => item.tone === 'warning' || item.tone === 'error',
  )

  return (
    <div className="pointer-events-none fixed right-4 bottom-4 left-4 z-50 flex flex-col items-end gap-2 sm:left-auto sm:w-full sm:max-w-sm">
      <div
        role="status"
        aria-label="Status notifications"
        className="flex w-full max-w-[calc(100vw-2rem)] flex-col gap-2 sm:max-w-sm"
      >
        {statusItems.map((item) => (
          <ToastCard
            key={item.id}
            item={item}
            onDismiss={dismiss}
            onPause={pauseAutoDismiss}
            onResume={resumeAutoDismiss}
          />
        ))}
      </div>

      <div
        role="alert"
        aria-label="Alert notifications"
        className="flex w-full max-w-[calc(100vw-2rem)] flex-col gap-2 sm:max-w-sm"
      >
        {alertItems.map((item) => (
          <ToastCard
            key={item.id}
            item={item}
            onDismiss={dismiss}
            onPause={pauseAutoDismiss}
            onResume={resumeAutoDismiss}
          />
        ))}
      </div>
    </div>
  )
}
