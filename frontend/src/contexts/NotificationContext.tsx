import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { generateRequestId } from '../services/api'

export type NotificationTone = 'info' | 'success' | 'warning' | 'error'

export interface NotificationItem {
  id: string
  tone: NotificationTone
  title: string
  message: string
  dedupeKey?: string
  correlationId?: string | null
  autoDismissMs: number | null
  createdAt: number
}

export interface NotifyOptions {
  tone: NotificationTone
  title: string
  message: string
  dedupeKey?: string
  correlationId?: string | null
  autoDismissMs?: number | null
}

interface NotificationTimerMeta {
  timerId: ReturnType<typeof setTimeout> | null
  remainingMs: number | null
  startedAt: number | null
  paused: boolean
}

interface NotificationContextValue {
  notifications: NotificationItem[]
  notify: (options: NotifyOptions) => string
  dismiss: (id: string) => void
  clearAll: () => void
  pauseAutoDismiss: (id: string) => void
  resumeAutoDismiss: (id: string) => void
}

const MAX_VISIBLE_NOTIFICATIONS = 4
const DEFAULT_AUTO_DISMISS_MS = 5_000

const NotificationContext = createContext<NotificationContextValue | null>(null)

function shouldAutoDismissByDefault(tone: NotificationTone): boolean {
  return tone === 'info' || tone === 'success'
}

export interface NotificationProviderProps {
  children: ReactNode
}

/**
 * Notification state provider with pure state updates (NOTIFY-01) and remaining
 * duration preservation on pause/resume (NOTIFY-02).
 */
export function NotificationProvider({ children }: NotificationProviderProps) {
  const [notifications, setNotifications] = useState<NotificationItem[]>([])
  const notificationsRef = useRef<NotificationItem[]>([])
  const timerMetaRef = useRef<Map<string, NotificationTimerMeta>>(new Map())

  const clearTimerFor = useCallback((id: string) => {
    const meta = timerMetaRef.current.get(id)
    if (meta && meta.timerId !== null) {
      clearTimeout(meta.timerId)
      meta.timerId = null
    }
  }, [])

  const removeMetaFor = useCallback(
    (id: string) => {
      clearTimerFor(id)
      timerMetaRef.current.delete(id)
    },
    [clearTimerFor],
  )

  const commitNotifications = useCallback((next: NotificationItem[]) => {
    notificationsRef.current = next
    setNotifications(next)
  }, [])

  const dismiss = useCallback(
    (id: string) => {
      removeMetaFor(id)
      const next = notificationsRef.current.filter((item) => item.id !== id)
      if (next.length !== notificationsRef.current.length) {
        commitNotifications(next)
      }
    },
    [commitNotifications, removeMetaFor],
  )

  const scheduleTimer = useCallback(
    (id: string, delayMs: number) => {
      clearTimerFor(id)
      const clampedDelay = Math.max(0, delayMs)
      const meta: NotificationTimerMeta = {
        timerId: null,
        remainingMs: clampedDelay,
        startedAt: Date.now(),
        paused: false,
      }
      meta.timerId = setTimeout(() => {
        const currentMeta = timerMetaRef.current.get(id)
        if (!currentMeta || currentMeta.paused) {
          return
        }
        timerMetaRef.current.delete(id)
        const next = notificationsRef.current.filter((item) => item.id !== id)
        commitNotifications(next)
      }, clampedDelay)
      timerMetaRef.current.set(id, meta)
    },
    [clearTimerFor, commitNotifications],
  )

  const notify = useCallback(
    (options: NotifyOptions): string => {
      const id = generateRequestId()
      const autoDismissMs =
        options.autoDismissMs !== undefined
          ? options.autoDismissMs
          : shouldAutoDismissByDefault(options.tone)
            ? DEFAULT_AUTO_DISMISS_MS
            : null

      const nextItem: NotificationItem = {
        id,
        tone: options.tone,
        title: options.title,
        message: options.message,
        dedupeKey: options.dedupeKey,
        correlationId: options.correlationId ?? null,
        autoDismissMs,
        createdAt: Date.now(),
      }

      // Compute deduplication and eviction OUTSIDE React state updater (NOTIFY-01).
      const prev = notificationsRef.current
      const afterDedupe: NotificationItem[] = []
      for (const item of prev) {
        if (options.dedupeKey && item.dedupeKey === options.dedupeKey) {
          removeMetaFor(item.id)
          continue
        }
        afterDedupe.push(item)
      }

      const combined = [...afterDedupe, nextItem]
      let nextList = combined
      if (combined.length > MAX_VISIBLE_NOTIFICATIONS) {
        const overflowCount = combined.length - MAX_VISIBLE_NOTIFICATIONS
        const evicted = combined.slice(0, overflowCount)
        for (const item of evicted) {
          removeMetaFor(item.id)
        }
        nextList = combined.slice(overflowCount)
      }

      commitNotifications(nextList)

      if (autoDismissMs !== null && autoDismissMs > 0) {
        scheduleTimer(id, autoDismissMs)
      } else {
        timerMetaRef.current.set(id, {
          timerId: null,
          remainingMs: null,
          startedAt: null,
          paused: false,
        })
      }

      return id
    },
    [commitNotifications, removeMetaFor, scheduleTimer],
  )

  const clearAll = useCallback(() => {
    for (const meta of timerMetaRef.current.values()) {
      if (meta.timerId !== null) {
        clearTimeout(meta.timerId)
        meta.timerId = null
      }
    }
    timerMetaRef.current.clear()
    commitNotifications([])
  }, [commitNotifications])

  const pauseAutoDismiss = useCallback(
    (id: string) => {
      const meta = timerMetaRef.current.get(id)
      if (!meta || meta.paused || meta.remainingMs === null) {
        return
      }
      const elapsed =
        meta.startedAt !== null ? Math.max(0, Date.now() - meta.startedAt) : 0
      meta.remainingMs = Math.max(0, meta.remainingMs - elapsed)
      meta.startedAt = null
      meta.paused = true
      clearTimerFor(id)
    },
    [clearTimerFor],
  )

  const resumeAutoDismiss = useCallback(
    (id: string) => {
      const meta = timerMetaRef.current.get(id)
      if (!meta || !meta.paused || meta.remainingMs === null) {
        return
      }
      if (meta.remainingMs <= 0) {
        dismiss(id)
        return
      }
      scheduleTimer(id, meta.remainingMs)
    },
    [dismiss, scheduleTimer],
  )

  useEffect(() => {
    const activeMeta = timerMetaRef.current
    return () => {
      for (const meta of activeMeta.values()) {
        if (meta.timerId !== null) {
          clearTimeout(meta.timerId)
          meta.timerId = null
        }
      }
      activeMeta.clear()
    }
  }, [])

  const value = useMemo<NotificationContextValue>(
    () => ({
      notifications,
      notify,
      dismiss,
      clearAll,
      pauseAutoDismiss,
      resumeAutoDismiss,
    }),
    [
      notifications,
      notify,
      dismiss,
      clearAll,
      pauseAutoDismiss,
      resumeAutoDismiss,
    ],
  )

  return (
    <NotificationContext.Provider value={value}>
      {children}
    </NotificationContext.Provider>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export function useNotifications(): NotificationContextValue {
  const context = useContext(NotificationContext)
  if (!context) {
    throw new Error(
      'useNotifications must be used within a NotificationProvider.',
    )
  }
  return context
}
