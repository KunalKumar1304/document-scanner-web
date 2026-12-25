import { StrictMode, type ReactNode } from 'react'
import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { NotificationProvider, useNotifications } from './NotificationContext'

function wrapper({ children }: { children: ReactNode }) {
  return <NotificationProvider>{children}</NotificationProvider>
}

function strictWrapper({ children }: { children: ReactNode }) {
  return (
    <StrictMode>
      <NotificationProvider>{children}</NotificationProvider>
    </StrictMode>
  )
}

describe('NotificationContext', () => {
  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('auto-dismisses success notifications and keeps error alerts persistent', () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useNotifications(), { wrapper })

    act(() => {
      result.current.notify({ tone: 'success', title: 'Done', message: 'Uploaded.' })
      result.current.notify({ tone: 'error', title: 'Fail', message: 'Broken.' })
    })
    expect(result.current.notifications).toHaveLength(2)

    act(() => {
      vi.advanceTimersByTime(5_000)
    })
    expect(result.current.notifications).toHaveLength(1)
    expect(result.current.notifications[0].tone).toBe('error')
  })

  it('preserves remaining duration on pause and resume (NOTIFY-02)', () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useNotifications(), { wrapper })

    let id = ''
    act(() => {
      id = result.current.notify({ tone: 'info', title: 'Info', message: 'Wait.' })
    })

    act(() => {
      vi.advanceTimersByTime(3_000)
      result.current.pauseAutoDismiss(id)
    })
    // Advance while paused — must remain visible.
    act(() => {
      vi.advanceTimersByTime(10_000)
    })
    expect(result.current.notifications).toHaveLength(1)

    // Resume — should dismiss after the remaining 2_000 ms, NOT a fresh 5_000 ms.
    act(() => {
      result.current.resumeAutoDismiss(id)
      vi.advanceTimersByTime(1_999)
    })
    expect(result.current.notifications).toHaveLength(1)

    act(() => {
      vi.advanceTimersByTime(1)
    })
    expect(result.current.notifications).toHaveLength(0)
  })

  it('deduplicates without duplicate timers and clears evicted timers (NOTIFY-01, NOTIFY-03)', () => {
    vi.useFakeTimers()
    const clearTimeoutSpy = vi.spyOn(globalThis, 'clearTimeout')
    const { result } = renderHook(() => useNotifications(), { wrapper })

    act(() => {
      result.current.notify({ tone: 'info', title: 'A', message: '1', dedupeKey: 'k1' })
      result.current.notify({ tone: 'info', title: 'B', message: '2', dedupeKey: 'k1' })
    })
    expect(result.current.notifications).toHaveLength(1)
    expect(result.current.notifications[0].title).toBe('B')
    expect(clearTimeoutSpy).toHaveBeenCalled()

    const clearsBeforeEviction = clearTimeoutSpy.mock.calls.length
    act(() => {
      result.current.notify({ tone: 'info', title: '1', message: 'm' })
      result.current.notify({ tone: 'info', title: '2', message: 'm' })
      result.current.notify({ tone: 'info', title: '3', message: 'm' })
      result.current.notify({ tone: 'info', title: '4', message: 'm' })
    })
    expect(result.current.notifications).toHaveLength(4)
    expect(result.current.notifications[0].title).toBe('1')
    expect(clearTimeoutSpy.mock.calls.length).toBeGreaterThan(clearsBeforeEviction)
  })

  it('clears timer on manual dismiss(), clearAll(), and unmount (NOTIFY-03)', () => {
    vi.useFakeTimers()
    const clearTimeoutSpy = vi.spyOn(globalThis, 'clearTimeout')
    const { result, unmount } = renderHook(() => useNotifications(), { wrapper })

    let id = ''
    act(() => {
      id = result.current.notify({ tone: 'success', title: 'One', message: '1' })
    })
    act(() => {
      result.current.dismiss(id)
    })
    expect(result.current.notifications).toHaveLength(0)

    act(() => {
      result.current.notify({ tone: 'info', title: 'Two', message: '2' })
      result.current.notify({ tone: 'success', title: 'Three', message: '3' })
    })
    act(() => {
      result.current.clearAll()
    })
    expect(result.current.notifications).toHaveLength(0)

    act(() => {
      result.current.notify({ tone: 'info', title: 'Four', message: '4' })
    })
    const clearsBeforeUnmount = clearTimeoutSpy.mock.calls.length
    unmount()
    expect(clearTimeoutSpy.mock.calls.length).toBeGreaterThan(clearsBeforeUnmount)
  })

  it('handles React StrictMode without duplicate notifications or timer leaks (NOTIFY-01)', () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useNotifications(), {
      wrapper: strictWrapper,
    })

    act(() => {
      result.current.notify({
        tone: 'success',
        title: 'Strict',
        message: 'Safe.',
        dedupeKey: 'strict-key',
      })
    })
    expect(result.current.notifications).toHaveLength(1)

    act(() => {
      vi.advanceTimersByTime(5_000)
    })
    expect(result.current.notifications).toHaveLength(0)
  })
})
