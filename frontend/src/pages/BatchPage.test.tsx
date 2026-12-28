import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from '../App'

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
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
        httpStatus: 200 as const,
        data: {
          ready: true,
          status: 'ready',
          storage_ok: true,
          engines: {
            classical_cv: {
              available: true,
              mandatory: true,
              state: 'operational' as const,
              reason: null,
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
              reason: 'not_installed',
            },
          },
          ocr_available: false,
          external_ai_enabled: false,
          checks: { storage: true, classical_cv: true, cpu: true },
        },
      }),
    ),
  }
})

describe('BatchPage routing and navigation', () => {
  afterEach(() => {
    cleanup()
  })

  it('renders /batch inside AppShell with desktop and mobile navigation links', async () => {
    render(
      <MemoryRouter initialEntries={['/batch']}>
        <App />
      </MemoryRouter>,
    )

    expect(
      screen.getByRole('heading', { name: 'Batch & Multi-Page' }),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Provisional boundary detector notice'),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Select images' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Capture with camera' }),
    ).toBeInTheDocument()

    const primaryLinks = screen
      .getByRole('navigation', { name: 'Primary navigation' })
      .querySelectorAll('a')
    expect(primaryLinks).toHaveLength(2)
    expect(primaryLinks[0]).toHaveTextContent('Single Scan')
    expect(primaryLinks[1]).toHaveTextContent('Batch & Multi-Page')
    expect(primaryLinks[1]).toHaveAttribute('href', '/batch')

    const mobileLinks = screen
      .getByRole('navigation', { name: 'Mobile navigation' })
      .querySelectorAll('a')
    expect(mobileLinks).toHaveLength(2)
    expect(mobileLinks[1]).toHaveTextContent('Batch & Multi-Page')

    expect(
      await screen.findByText('Connected · Ready'),
    ).toBeInTheDocument()
  })
})
