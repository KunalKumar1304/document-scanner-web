import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { NotificationProvider } from '../../contexts/NotificationContext'
import { ThemeProvider } from '../../contexts/ThemeContext'
import AppShell from './AppShell'

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>()
  return {
    ...actual,
    getHealth: vi.fn(),
    getReadiness: vi.fn(),
  }
})

import { getHealth, getReadiness } from '../../services/api'

function renderShell(initialEntry = '/') {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <ThemeProvider>
        <NotificationProvider>
          <Routes>
            <Route element={<AppShell />}>
              <Route path="/" element={<h1>Home Outlet</h1>} />
              <Route path="*" element={<h1>Fallback Outlet</h1>} />
            </Route>
          </Routes>
        </NotificationProvider>
      </ThemeProvider>
    </MemoryRouter>,
  )
}

describe('AppShell', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    document.documentElement.classList.remove('dark')

    vi.mocked(getHealth).mockResolvedValue({
      status: 'healthy',
      service: 'document-scanner-api',
      version: '0.1.0',
    })
    vi.mocked(getReadiness).mockResolvedValue({
      httpStatus: 503,
      data: {
        ready: false,
        status: 'not_ready',
        storage_ok: true,
        engines: {
          classical_cv: {
            available: false,
            mandatory: true,
            state: 'failed',
            reason: 'cv2 is not installed',
          },
        },
        devices: {
          cpu: {
            available: true,
            mandatory: true,
            state: 'operational',
            reason: null,
          },
          cuda: {
            available: false,
            mandatory: false,
            state: 'unavailable',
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
    })
  })

  afterEach(() => {
    cleanup()
  })

  it('renders landmarks, skip link, exact privacy footer, non-nested live regions, and Outlet', async () => {
    renderShell('/')

    expect(
      screen.getByRole('link', { name: 'Skip to main content' }),
    ).toHaveAttribute('href', '#main-content')
    expect(screen.getByRole('banner')).toBeInTheDocument()
    expect(
      screen.getByRole('navigation', { name: 'Primary navigation' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('main')).toHaveAttribute('id', 'main-content')
    expect(
      screen.getByRole('heading', { name: 'Home Outlet' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('contentinfo')).toHaveTextContent(
      'Images are sent to the configured Document Scanner backend for processing. The Phase 5 frontend does not directly call external AI or third-party services. Any downstream processing depends on the backend deployment and configuration.',
    )

    const statusRegion = screen.getByRole('status', {
      name: 'Status notifications',
    })
    const alertRegion = screen.getByRole('alert', {
      name: 'Alert notifications',
    })
    expect(statusRegion.contains(alertRegion)).toBe(false)
    expect(alertRegion.contains(statusRegion)).toBe(false)

    expect(
      await screen.findByText('Connected · Not ready'),
    ).toBeInTheDocument()
  })

  it('toggles diagnostics showing HTTP 503 not_ready while keeping liveness Connected', async () => {
    const user = userEvent.setup()
    renderShell('/')

    const toggle = await screen.findByRole('button', {
      name: /System status: Connected · Not ready/i,
    })
    await user.click(toggle)

    expect(
      screen.getByRole('heading', { name: 'System diagnostics' }),
    ).toHaveAttribute('id', 'system-diagnostics-heading')
    expect(screen.getByText('Connected')).toBeInTheDocument()
    expect(screen.getByText('not_ready')).toBeInTheDocument()
    expect(screen.getByText('Not ready (HTTP 503)')).toBeInTheDocument()
    expect(screen.getByText('failed')).toBeInTheDocument()
    expect(screen.getByText('cv2 is not installed')).toBeInTheDocument()
  })

  it('supports accessible theme toggling and renders fallback Outlet for unknown routes', async () => {
    const user = userEvent.setup()
    renderShell('/missing')

    expect(
      screen.getByRole('heading', { name: 'Fallback Outlet' }),
    ).toBeInTheDocument()

    const themeButton = screen.getByRole('button', {
      name: 'Switch to dark mode',
    })
    expect(themeButton).toHaveAttribute('aria-pressed', 'false')

    await user.click(themeButton)
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    expect(
      screen.getByRole('button', { name: 'Switch to light mode' }),
    ).toHaveAttribute('aria-pressed', 'true')
  })
})
