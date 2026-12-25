import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { ApiClientError, createSession, deleteSession } from '../services/api'

export type SessionLifecycleStatus =
  | 'idle'
  | 'creating'
  | 'active'
  | 'closing'
  | 'expired'
  | 'error'

export interface SessionState {
  sessionId: string | null
  createdAt: string | null
  expiresAt: string | null
  status: SessionLifecycleStatus
  error: ApiClientError | null
}

interface SessionContextValue extends SessionState {
  /**
   * Lazily returns the active session ID or creates a new session.
   * Concurrent calls share a single in-flight creation promise (C-04).
   */
  ensureSession: () => Promise<string>
  markSessionExpired: (error?: ApiClientError | null) => void
  resetSession: () => Promise<void>
  closeSession: () => Promise<boolean>
}

const INITIAL_STATE: SessionState = {
  sessionId: null,
  createdAt: null,
  expiresAt: null,
  status: 'idle',
  error: null,
}

const SessionContext = createContext<SessionContextValue | null>(null)

export interface SessionProviderProps {
  children: ReactNode
}

export function SessionProvider({ children }: SessionProviderProps) {
  const [state, setState] = useState<SessionState>(INITIAL_STATE)
  const sessionIdRef = useRef<string | null>(null)
  const inFlightCreateRef = useRef<Promise<string> | null>(null)
  const epochRef = useRef(0)

  const ensureSession = useCallback((): Promise<string> => {
    if (sessionIdRef.current) {
      return Promise.resolve(sessionIdRef.current)
    }

    if (inFlightCreateRef.current) {
      return inFlightCreateRef.current
    }

    const activeEpoch = epochRef.current
    setState((prev) => ({
      ...prev,
      status: 'creating',
      error: null,
    }))

    const createPromise = createSession()
      .then((response) => {
        // SESSION-01: Never return or activate a session from an obsolete epoch.
        if (epochRef.current !== activeEpoch) {
          throw new ApiClientError({
            message: 'Session creation was invalidated before completion.',
            code: 'session_invalidated',
            isAborted: true,
            isTimeout: false,
          })
        }
        sessionIdRef.current = response.session_id
        setState({
          sessionId: response.session_id,
          createdAt: response.created_at,
          expiresAt: response.expires_at,
          status: 'active',
          error: null,
        })
        return response.session_id
      })
      .catch((err: unknown) => {
        // SESSION-01: Propagate invalidation without polluting current state.
        if (epochRef.current !== activeEpoch) {
          if (err instanceof ApiClientError && err.code === 'session_invalidated') {
            throw err
          }
          throw new ApiClientError({
            message: 'Session creation was invalidated before completion.',
            code: 'session_invalidated',
            isAborted: true,
            isTimeout: false,
            cause: err,
          })
        }
        const apiError =
          err instanceof ApiClientError
            ? err
            : new ApiClientError({
                message: 'Failed to create a scanning session.',
                code: 'session_create_failed',
                cause: err,
              })
        setState((prev) => ({
          ...prev,
          sessionId: null,
          createdAt: null,
          expiresAt: null,
          status: 'error',
          error: apiError,
        }))
        throw apiError
      })
      .finally(() => {
        if (epochRef.current === activeEpoch) {
          inFlightCreateRef.current = null
        }
      })

    inFlightCreateRef.current = createPromise
    return createPromise
  }, [])

  const markSessionExpired = useCallback((error: ApiClientError | null = null) => {
    epochRef.current += 1
    sessionIdRef.current = null
    inFlightCreateRef.current = null
    setState({
      sessionId: null,
      createdAt: null,
      expiresAt: null,
      status: 'expired',
      error,
    })
  }, [])

  const closeSession = useCallback(async (): Promise<boolean> => {
    const activeId = sessionIdRef.current
    if (!activeId) {
      // SESSION-02: Invalidate any pending session creation even without an active ID.
      epochRef.current += 1
      inFlightCreateRef.current = null
      setState(INITIAL_STATE)
      return true
    }

    const activeEpoch = epochRef.current
    setState((prev) => ({
      ...prev,
      status: 'closing',
      error: null,
    }))

    try {
      await deleteSession(activeId)
      if (epochRef.current === activeEpoch) {
        epochRef.current += 1
        sessionIdRef.current = null
        inFlightCreateRef.current = null
        setState(INITIAL_STATE)
      }
      return true
    } catch (err: unknown) {
      const apiError =
        err instanceof ApiClientError
          ? err
          : new ApiClientError({
              message: 'Failed to close the active session.',
              code: 'session_delete_failed',
              cause: err,
            })

      // Session already absent/expired on server -> clear local session cleanly.
      if (apiError.status === 404) {
        if (epochRef.current === activeEpoch) {
          epochRef.current += 1
          sessionIdRef.current = null
          inFlightCreateRef.current = null
          setState(INITIAL_STATE)
        }
        return true
      }

      // 409 session_cleanup_pending -> keep sessionId so user can retry safely.
      if (epochRef.current === activeEpoch) {
        setState((prev) => ({
          ...prev,
          status: apiError.code === 'session_cleanup_pending' ? 'closing' : 'error',
          error: apiError,
        }))
      }
      return false
    }
  }, [])

  const resetSession = useCallback(async (): Promise<void> => {
    const previousId = sessionIdRef.current
    epochRef.current += 1
    sessionIdRef.current = null
    inFlightCreateRef.current = null
    setState(INITIAL_STATE)

    if (previousId) {
      try {
        await deleteSession(previousId)
      } catch {
        // Best-effort cleanup; TTL reaper removes any leftover ephemeral session.
      }
    }
  }, [])

  const value = useMemo<SessionContextValue>(
    () => ({
      ...state,
      ensureSession,
      markSessionExpired,
      resetSession,
      closeSession,
    }),
    [state, ensureSession, markSessionExpired, resetSession, closeSession],
  )

  return (
    <SessionContext.Provider value={value}>{children}</SessionContext.Provider>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export function useSession(): SessionContextValue {
  const context = useContext(SessionContext)
  if (!context) {
    throw new Error('useSession must be used within a SessionProvider.')
  }
  return context
}
