import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'

vi.mock('./services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./services/api')>()
  return {
    ...actual,
    getHealth: vi.fn(() =>
      Promise.resolve({
        status: 'healthy',
        service: 'document-scanner-api',
        version: '0.1.0',
      }),
    ),
    getReadiness: vi.fn(() =>
      Promise.resolve({
        httpStatus: 503 as const,
        data: {
          ready: false,
          status: 'not_ready',
          storage_ok: true,
          engines: {
            classical_cv: {
              available: false,
              mandatory: true,
              state: 'unavailable' as const,
              reason: 'cv2 is not installed',
            },
          },
          devices: {
            cpu: {
              available: true,
              mandatory: true,
              state: 'operational' as const,
              reason: null,
            },
            cuda: {
              available: false,
              mandatory: false,
              state: 'unavailable' as const,
              reason: 'CUDA not available',
            },
          },
          ocr_available: false,
          external_ai_enabled: false,
          checks: {
            storage: true,
            classical_cv: false,
          },
        },
      }),
    ),
  }
})

import { getHealth } from './services/api'

describe('Application routing', () => {
  afterEach(() => {
    cleanup()
  })

  it('renders the home page inside the application shell', async () => {
    render(
      <MemoryRouter initialEntries={['/']}>
        <App />
      </MemoryRouter>,
    )

    expect(screen.getByRole('banner')).toBeInTheDocument()
    expect(screen.getByRole('main')).toBeInTheDocument()
    expect(
      screen.getByRole('navigation', { name: 'Primary navigation' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('contentinfo')).toBeInTheDocument()

    expect(
      screen.getByRole('heading', { name: 'Document Workspace' }),
    ).toBeInTheDocument()

    expect(
      await screen.findByText('Connected · Not ready'),
    ).toBeInTheDocument()

    const statusRegion = screen.getByRole('status', {
      name: 'Status notifications',
    })
    const alertRegion = screen.getByRole('alert', {
      name: 'Alert notifications',
    })
    expect(statusRegion.contains(alertRegion)).toBe(false)
    expect(alertRegion.contains(statusRegion)).toBe(false)
  })

  it('aborts the initial health requests on unmount (APP-01)', () => {
    const getHealthMock = vi.mocked(getHealth)
    getHealthMock.mockClear()

    const { unmount } = render(
      <MemoryRouter initialEntries={['/']}>
        <App />
      </MemoryRouter>,
    )

    // Single health probe owned by AppShell now that HomePage renders ScannerWorkspace.
    expect(getHealthMock).toHaveBeenCalledTimes(1)
    const signal = getHealthMock.mock.calls[0][0]
    expect(signal).toBeInstanceOf(AbortSignal)
    expect(signal?.aborted).toBe(false)

    unmount()
    expect(signal?.aborted).toBe(true)
  })

  it('renders the not found page inside the shell for unknown routes', () => {
    render(
      <MemoryRouter initialEntries={['/unknown-route']}>
        <App />
      </MemoryRouter>,
    )

    expect(screen.getByRole('banner')).toBeInTheDocument()
    expect(screen.getByRole('main')).toBeInTheDocument()
    expect(screen.getByRole('contentinfo')).toBeInTheDocument()

    expect(
      screen.getByRole('heading', { name: 'Page not found' }),
    ).toBeInTheDocument()

    expect(
      screen.getByRole('link', { name: 'Return Home' }),
    ).toHaveAttribute('href', '/')
  })
})