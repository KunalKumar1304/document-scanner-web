import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiClientError, classifyDocumentImage } from '../../services/api'
import type { ClassifyResponse } from '../../types/api'
import ClassificationPanel from './ClassificationPanel'

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>()
  return {
    ...actual,
    classifyDocumentImage: vi.fn(),
  }
})

const mockClassify = vi.mocked(classifyDocumentImage)

function makeClassifyResponse(
  overrides: Partial<ClassifyResponse> = {},
): ClassifyResponse {
  return {
    label: 'Invoices',
    classification_score: 0.83,
    confidence_estimate: 0.89,
    margin: 0.46,
    is_uncertain: false,
    uncertainty_reasons: [],
    confidence_kind: 'heuristic_estimate',
    confidence_version: 'classification-confidence-v1',
    confidence_threshold: 0.55,
    margin_threshold: 0.12,
    score_kind: 'heuristic_rule_score',
    fallback_reason: null,
    top_k: [
      {
        rank: 1,
        label: 'Invoices',
        classification_score: 0.83,
        evidence_summary: 'Top cue: invoice_table_grid (+0.34).',
        contributions: [
          {
            rule_id: 'invoice_table_grid',
            feature_keys: ['structural.table_grid_score'],
            weight: 0.36,
            cue_strength: 0.94,
            contribution: 0.338,
            explanation: 'Interior multi-row/column table grid.',
          },
        ],
      },
      {
        rank: 2,
        label: 'Forms',
        classification_score: 0.37,
        evidence_summary: 'No strong form widget cues.',
        contributions: [],
      },
    ],
    all_scores: {
      Invoices: 0.83,
      Forms: 0.37,
      Receipts: 0.15,
      Letters: 0.12,
      Certificates: 0.08,
      'Identity Cards': 0.04,
      'General Documents': 0.0,
    },
    target: 'warped',
    width: 600,
    height: 840,
    working_width: 600,
    working_height: 840,
    scale_factor: 1.0,
    is_blank_or_low_info: false,
    feature_version: 'classical-layout-v1',
    algorithm_version: 'classical-layout-v1',
    is_provisional: true,
    is_calibrated: false,
    calibration_status: 'provisional_uncalibrated',
    provisional_note:
      'Heuristic estimate derived from raw classical CV rule score strength and top-two margin. Provisional and uncalibrated; NOT a calibrated probability.',
    ...overrides,
  }
}

describe('ClassificationPanel', () => {
  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
  })

  it('renders empty, loading, clear heuristic match, top-K, and expandable evidence', async () => {
    const user = userEvent.setup()
    let resolveFn!: (v: ClassifyResponse) => void
    mockClassify.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveFn = resolve
        }),
    )

    render(<ClassificationPanel sessionId="sess-1" imageId="img-1" />)
    expect(screen.getByText(/across seven classes/i)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Classify document/i }))
    expect(screen.getByRole('status')).toHaveTextContent(
      /Running classical layout classification/i,
    )

    resolveFn(makeClassifyResponse())
    expect(await screen.findByText('Invoices')).toBeInTheDocument()
    expect(screen.getByText(/Clear heuristic match/i)).toBeInTheDocument()
    expect(screen.getByText(/0\.89 \(not probability\)/i)).toBeInTheDocument()
    expect(screen.getByText(/NOT a calibrated probability/i)).toBeInTheDocument()
    expect(screen.getByText('#1 Invoices')).toBeInTheDocument()
    expect(screen.getByText('#2 Forms')).toBeInTheDocument()

    await user.click(screen.getByText(/View rule contributions/i))
    expect(screen.getByText('invoice_table_grid')).toBeInTheDocument()
  })

  it('shows non-color-only uncertainty indicator and reasons', async () => {
    const user = userEvent.setup()
    mockClassify.mockResolvedValue(
      makeClassifyResponse({
        label: 'General Documents',
        classification_score: 0.45,
        confidence_estimate: 0.48,
        margin: 0.05,
        is_uncertain: true,
        uncertainty_reasons: ['small_top_two_margin', 'low_confidence_estimate'],
        fallback_reason: 'conflicting_specific_evidence',
      }),
    )
    render(<ClassificationPanel sessionId="sess-1" imageId="img-1" />)
    await user.click(screen.getByRole('button', { name: /Classify document/i }))
    expect(await screen.findByText(/Uncertain — review manually/i)).toBeInTheDocument()
    expect(
      screen.getByText(/small_top_two_margin, low_confidence_estimate/i),
    ).toBeInTheDocument()
  })

  it('handles 404/500 errors and supports retry', async () => {
    const user = userEvent.setup()
    mockClassify
      .mockRejectedValueOnce(
        new ApiClientError({
          message: 'session gone',
          code: 'session_not_found',
          status: 404,
        }),
      )
      .mockRejectedValueOnce(
        new ApiClientError({
          message: 'boom',
          code: 'internal_error',
          status: 500,
        }),
      )
      .mockResolvedValueOnce(makeClassifyResponse())

    render(<ClassificationPanel sessionId="sess-1" imageId="img-1" />)
    await user.click(screen.getByRole('button', { name: /Classify document/i }))
    expect(await screen.findByText(/Session Expired or Unavailable/i)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Classify document/i }))
    const retryBtn = await screen.findByRole('button', { name: /Retry/i })
    await user.click(retryBtn)
    expect(await screen.findByText('Invoices')).toBeInTheDocument()
  })

  it('prevents stale response after unmounting on image switch', async () => {
    const user = userEvent.setup()
    let resolveFn!: (v: ClassifyResponse) => void
    mockClassify.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveFn = resolve
        }),
    )

    const { rerender } = render(
      <ClassificationPanel key="img-1" sessionId="sess-1" imageId="img-1" />,
    )
    await user.click(screen.getByRole('button', { name: /Classify document/i }))
    rerender(
      <ClassificationPanel key="img-2" sessionId="sess-1" imageId="img-2" />,
    )
    resolveFn(makeClassifyResponse({ label: 'Receipts' }))
    await waitFor(() => {
      expect(screen.queryByText('Receipts')).not.toBeInTheDocument()
    })
  })
})
