import { useCallback, useEffect, useRef, useState } from 'react'
import { getHealth, getReadiness } from '../services/api'
import type { HealthResponse, ReadinessCheckResult } from '../types/api'
import {
  mapApiErrorToUserMessage,
  shouldSuppressError,
  type UserErrorMessage,
} from '../utils/errorMessages'

export type LivenessStatus = 'checking' | 'connected' | 'unavailable'
export type ReadinessStatus = 'checking' | 'ready' | 'not_ready' | 'error'

export interface HealthAndReadinessState {
  livenessStatus: LivenessStatus
  health: HealthResponse | null
  livenessError: UserErrorMessage | null
  readinessStatus: ReadinessStatus
  readiness: ReadinessCheckResult | null
  readinessError: UserErrorMessage | null
  lastCheckedAt: string | null
  refresh: () => Promise<void>
}

/**
 * Fetches backend liveness (`GET /api/v1/health`) and canonical readiness
 * (`GET /api/v1/ready`) independently so HTTP 503 `not_ready` capability reports
 * never mislabel a live backend as unavailable.
 *
 * HEALTH-01: Unmount cleanup always aborts the latest active controller via
 * `abortRef.current` and invalidates in-flight results via `requestIdRef`.
 */
export function useHealthStatus(): HealthAndReadinessState {
  const [livenessStatus, setLivenessStatus] =
    useState<LivenessStatus>('checking')
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [livenessError, setLivenessError] = useState<UserErrorMessage | null>(
    null,
  )

  const [readinessStatus, setReadinessStatus] =
    useState<ReadinessStatus>('checking')
  const [readiness, setReadiness] = useState<ReadinessCheckResult | null>(null)
  const [readinessError, setReadinessError] = useState<UserErrorMessage | null>(
    null,
  )
  const [lastCheckedAt, setLastCheckedAt] = useState<string | null>(null)

  const abortRef = useRef<AbortController | null>(null)
  const requestIdRef = useRef(0)
  const mountedRef = useRef(true)

  const applyProbeOutcomes = useCallback(
    (
      healthOutcome: PromiseSettledResult<HealthResponse>,
      readinessOutcome: PromiseSettledResult<ReadinessCheckResult>,
    ) => {
      if (healthOutcome.status === 'fulfilled') {
        setHealth(healthOutcome.value)
        setLivenessStatus('connected')
        setLivenessError(null)
      } else if (!shouldSuppressError(healthOutcome.reason)) {
        setHealth(null)
        setLivenessStatus('unavailable')
        setLivenessError(mapApiErrorToUserMessage(healthOutcome.reason))
      }

      if (readinessOutcome.status === 'fulfilled') {
        const result = readinessOutcome.value
        setReadiness(result)
        setReadinessStatus(
          result.httpStatus === 200 && result.data.ready ? 'ready' : 'not_ready',
        )
        setReadinessError(null)
      } else if (!shouldSuppressError(readinessOutcome.reason)) {
        setReadiness(null)
        setReadinessStatus('error')
        setReadinessError(mapApiErrorToUserMessage(readinessOutcome.reason))
      }

      setLastCheckedAt(new Date().toISOString())
    },
    [],
  )

  const refresh = useCallback(async () => {
    abortRef.current?.abort()
    const controller = new AbortController()
    const currentRequestId = ++requestIdRef.current
    abortRef.current = controller

    setLivenessStatus('checking')
    setReadinessStatus('checking')
    setLivenessError(null)
    setReadinessError(null)

    const [healthOutcome, readinessOutcome] = await Promise.allSettled([
      getHealth(controller.signal),
      getReadiness(controller.signal),
    ])

    if (
      !mountedRef.current ||
      controller.signal.aborted ||
      requestIdRef.current !== currentRequestId
    ) {
      return
    }

    applyProbeOutcomes(healthOutcome, readinessOutcome)
  }, [applyProbeOutcomes])

  useEffect(() => {
    mountedRef.current = true
    abortRef.current?.abort()
    const controller = new AbortController()
    const currentRequestId = ++requestIdRef.current
    abortRef.current = controller

    void Promise.allSettled([
      getHealth(controller.signal),
      getReadiness(controller.signal),
    ]).then(([healthOutcome, readinessOutcome]) => {
      if (
        !mountedRef.current ||
        controller.signal.aborted ||
        requestIdRef.current !== currentRequestId
      ) {
        return
      }
      applyProbeOutcomes(healthOutcome, readinessOutcome)
    })

    return () => {
      mountedRef.current = false
      requestIdRef.current += 1
      abortRef.current?.abort()
      abortRef.current = null
    }
  }, [applyProbeOutcomes])

  return {
    livenessStatus,
    health,
    livenessError,
    readinessStatus,
    readiness,
    readinessError,
    lastCheckedAt,
    refresh,
  }
}
