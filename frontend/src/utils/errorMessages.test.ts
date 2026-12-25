import { describe, expect, it } from 'vitest'
import { ApiClientError } from '../services/api'
import {
  isApiErrorLike,
  mapApiErrorToUserMessage,
  shouldSuppressError,
} from './errorMessages'

describe('errorMessages', () => {
  it('suppresses intentional caller cancellation and distinguishes timeout', () => {
    const aborted = new ApiClientError({
      message: 'Request was cancelled.',
      code: 'request_aborted',
      isAborted: true,
      isTimeout: false,
    })
    expect(shouldSuppressError(aborted)).toBe(true)
    expect(mapApiErrorToUserMessage(aborted).actionType).toBe('none')

    const timedOut = new ApiClientError({
      message: 'Timed out.',
      code: 'client_timeout',
      isTimeout: true,
      isAborted: false,
      correlationId: 'cid-123',
    })
    expect(shouldSuppressError(timedOut)).toBe(false)
    const mapped = mapApiErrorToUserMessage(timedOut)
    expect(mapped.title).toBe('Request Timed Out')
    expect(mapped.retryable).toBe(true)
    expect(mapped.correlationId).toBe('cid-123')
  })

  it('maps specific backend error codes to recovery guidance', () => {
    const err = new ApiClientError({
      message: 'Bad sig',
      code: 'invalid_image_signature',
      status: 415,
      correlationId: 'req-42',
    })
    const mapped = mapApiErrorToUserMessage(err)
    expect(mapped.title).toBe('Invalid Image File')
    expect(mapped.actionType).toBe('choose_file')
    expect(mapped.correlationId).toBe('req-42')

    const expired = mapApiErrorToUserMessage(
      new ApiClientError({
        message: 'Expired',
        code: 'session_expired',
        status: 404,
      }),
    )
    expect(expired.actionType).toBe('new_session')
  })

  it('falls back by HTTP status when code is unknown', () => {
    const mapped = mapApiErrorToUserMessage(
      new ApiClientError({
        message: 'Some internal detail',
        code: 'http_429',
        status: 429,
      }),
    )
    expect(mapped.title).toBe('Too Many Requests')
    expect(mapped.retryable).toBe(true)
  })

  it('handles network errors and non-Error values safely without [object Object]', () => {
    const net = mapApiErrorToUserMessage(
      new ApiClientError({
        message: 'offline',
        code: 'network_error',
        isNetworkError: true,
      }),
    )
    expect(net.title).toBe('Cannot Reach Backend')
    expect(net.actionType).toBe('check_backend')

    const unknown = mapApiErrorToUserMessage({ foo: 'bar' })
    expect(unknown.message).not.toContain('[object Object]')
    expect(unknown.code).toBe('unknown_error')
  })

  it('validates all required properties in isApiErrorLike() (ERROR-02)', () => {
    const valid = new ApiClientError({
      message: 'msg',
      code: 'bad_request',
      status: 400,
      correlationId: 'cid-1',
    })
    expect(isApiErrorLike(valid)).toBe(true)

    expect(
      isApiErrorLike({
        name: 'ApiClientError',
        code: 'bad_request',
        message: 'msg',
        status: null,
        correlationId: null,
        isNetworkError: false,
        isTimeout: false,
        isAborted: false,
      }),
    ).toBe(true)

    // Missing name / status / correlationId must fail.
    expect(
      isApiErrorLike({
        code: 'bad_request',
        message: 'msg',
        isNetworkError: false,
        isTimeout: false,
        isAborted: false,
      }),
    ).toBe(false)
    expect(
      isApiErrorLike({
        name: 'ApiClientError',
        code: 'bad_request',
        message: 'msg',
        status: '400',
        correlationId: null,
        isNetworkError: false,
        isTimeout: false,
        isAborted: false,
      }),
    ).toBe(false)
    expect(isApiErrorLike(null)).toBe(false)
  })
})
