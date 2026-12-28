import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiClientError, assessImageQuality } from '../../services/api'
import type { QualityAssessResponse } from '../../types/api'
import QualityAssessmentPanel from './QualityAssessmentPanel'

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>()
  return {
    ...actual,
    assessImageQuality: vi.fn(),
  }
})

const mockAssess = vi.mocked(assessImageQuality)

function makeResponse(
  overrides: Partial<QualityAssessResponse> = {},
): QualityAssessResponse {
  return {
    target: 'original',
    width: 800,
    height: 1000,
    algorithm_version: 'quality-classical-v1',
    scoring_config_version: 'quality-scoring-v1',
    recommendations_version: 'quality-recommendations-v1',
    is_provisional: true,
    is_calibrated: false,
    calibration_status: 'provisional_uncalibrated',
    blur: {
      laplacian_variance: 42.5,
      modified_laplacian: 6.2,
      luminance_std: 45.0,
      original_width: 800,
      original_height: 1000,
      working_width: 800,
      working_height: 1000,
      scale_factor: 1.0,
      is_flat: false,
      is_too_small: false,
      normalized_score: 0.4,
      normalized_score_basis: 'provisional',
      tier: 'Blurry',
      warning: true,
      interpretation: 'blurry',
      is_provisional: true,
      calibration_status: 'provisional_uncalibrated',
    },
    brightness: {
      mean: 160,
      std: 40,
      p5: 30,
      p50: 170,
      p95: 225,
      local_mean_std: 8,
      local_min_mean: 145,
      local_max_mean: 172,
      local_range: 27,
      grid_rows: 4,
      grid_cols: 4,
      normalized_score: 0.92,
      normalized_score_basis: 'provisional',
      classification: 'Optimal',
      is_too_dark: false,
      is_too_bright: false,
      is_uneven: false,
      warning: false,
      interpretation: 'optimal',
      is_provisional: true,
      calibration_status: 'provisional_uncalibrated',
    },
    overexposure: {
      saturated_percent: 0.5,
      interior_saturated_percent: 0.5,
      margin_saturated_percent: 0,
      pure_clipped_percent: 0,
      midtone_paper_percent: 80,
      dark_content_percent: 12,
      largest_cluster_area_percent: 0,
      localized_glare_cluster_count: 0,
      text_overlapping_glare_count: 0,
      clusters: [],
      normalized_score: 0.95,
      normalized_score_basis: 'provisional',
      likely_white_background: false,
      has_localized_glare: false,
      is_widespread_overexposure: false,
      text_region_clipped: false,
      classification: 'Normal',
      warning: false,
      interpretation: 'normal',
      is_provisional: true,
      calibration_status: 'provisional_uncalibrated',
    },
    contrast: {
      rms_contrast: 55,
      dynamic_range: 170,
      p5: 30,
      p95: 200,
      michelson_global: 0.74,
      local_contrast_median: 120,
      local_michelson_median: 0.65,
      grid_rows: 4,
      grid_cols: 4,
      otsu_threshold: 110,
      background_mean: 200,
      foreground_mean: 30,
      foreground_fraction: 0.12,
      text_background_delta: 170,
      is_blank_or_uniform: false,
      normalized_score: 0.9,
      normalized_score_basis: 'provisional',
      is_low_dynamic_range: false,
      is_low_rms: false,
      is_low_separation: false,
      is_low_local_contrast: false,
      classification: 'Acceptable',
      warning: false,
      interpretation: 'acceptable',
      is_provisional: true,
      calibration_status: 'provisional_uncalibrated',
    },
    sub_scores: {
      blur: 0.4,
      brightness: 0.92,
      overexposure: 0.95,
      contrast: 0.9,
    },
    raw_weighted_score: 73.9,
    score: 45.0,
    tier: 'Poor',
    is_indeterminate: false,
    indeterminate_reasons: [],
    applied_caps: [
      {
        code: 'critical_blur',
        cap_value: 45.0,
        evidence_keys: ['blur.tier'],
        reason: 'Severe blur capped at 45.0 (provisional).',
      },
    ],
    weights: {
      blur: 0.35,
      contrast: 0.25,
      brightness: 0.2,
      overexposure: 0.2,
    },
    recommendations: [
      {
        id: 'blur_capture_severe',
        dimension: 'blur',
        category: 'capture_advice',
        priority: 'critical',
        message: 'Hold the camera steady and rescan.',
        evidence_keys: ['blur.tier', 'blur.laplacian_variance'],
        suggested_action: {
          action_id: 'apply_sharpen_mild',
          label: 'Apply mild sharpening',
          params: { mode: 'original', sharpen: 0.4 },
        },
        irreversible_loss_note: 'Cannot recover lost focus detail.',
      },
    ],
    ...overrides,
  }
}

describe('QualityAssessmentPanel', () => {
  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
  })

  it('renders empty state, loading, success diagnostics, caps, and recommendations', async () => {
    const user = userEvent.setup()
    let resolveFn!: (v: QualityAssessResponse) => void
    mockAssess.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveFn = resolve
        }),
    )

    render(
      <QualityAssessmentPanel
        sessionId="sess-1"
        imageId="img-1"
        hasScan={false}
      />,
    )
    expect(screen.getByText(/Run quality assessment to inspect/i)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Assess quality/i }))
    expect(screen.getByRole('status')).toHaveTextContent(/Analyzing original image/i)

    resolveFn(makeResponse())
    expect(await screen.findByText(/Poor \(45\.0 \/ 100\)/i)).toBeInTheDocument()
    expect(screen.getByText(/Provisional · Uncalibrated/i)).toBeInTheDocument()
    expect(screen.getByText(/Severe blur capped at 45\.0/i)).toBeInTheDocument()
    expect(screen.getByText(/Hold the camera steady and rescan/i)).toBeInTheDocument()
    expect(screen.getByText(/apply_sharpen_mild/i)).toBeInTheDocument()
    expect(screen.getByText(/blur\.tier, blur\.laplacian_variance/i)).toBeInTheDocument()
  })

  it('renders empty recommendations message cleanly', async () => {
    const user = userEvent.setup()
    mockAssess.mockResolvedValue(
      makeResponse({
        recommendations: [],
        applied_caps: [],
        score: 91.5,
        tier: 'Excellent',
      }),
    )
    render(
      <QualityAssessmentPanel
        sessionId="sess-1"
        imageId="img-1"
        hasScan={true}
      />,
    )
    await user.click(screen.getByRole('button', { name: /Assess quality/i }))
    expect(
      await screen.findByText(/No quality warnings or recommendations/i),
    ).toBeInTheDocument()
  })

  it.each([
    ['warped_image_unavailable', 422, /Warped Scan Unavailable/i],
    ['validation_error', 422, /Validation Failed/i],
    ['session_not_found', 404, /Session Expired or Unavailable/i],
    ['image_not_found', 404, /Image Not Found/i],
    ['internal_error', 500, /Unexpected Server Error/i],
  ])('maps %s (%d) error state safely', async (code, status, expected) => {
    const user = userEvent.setup()
    mockAssess.mockRejectedValue(
      new ApiClientError({ message: 'err', code, status }),
    )
    render(
      <QualityAssessmentPanel
        sessionId="sess-1"
        imageId="img-1"
        hasScan={false}
      />,
    )
    await user.click(screen.getByRole('button', { name: /Assess quality/i }))
    expect(await screen.findByText(expected)).toBeInTheDocument()
  })

  it('supports retry after retryable server error', async () => {
    const user = userEvent.setup()
    mockAssess
      .mockRejectedValueOnce(
        new ApiClientError({
          message: 'boom',
          code: 'internal_error',
          status: 500,
        }),
      )
      .mockResolvedValueOnce(makeResponse({ recommendations: [], applied_caps: [], score: 88, tier: 'Excellent' }))

    render(
      <QualityAssessmentPanel
        sessionId="sess-1"
        imageId="img-1"
        hasScan={false}
      />,
    )
    await user.click(screen.getByRole('button', { name: /Assess quality/i }))
    const retryBtn = await screen.findByRole('button', { name: /Retry/i })
    await user.click(retryBtn)
    expect(await screen.findByText(/Excellent \(88\.0 \/ 100\)/i)).toBeInTheDocument()
  })

  it('ignores stale responses after changing target', async () => {
    const user = userEvent.setup()
    let resolveOriginal!: (v: QualityAssessResponse) => void
    mockAssess.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveOriginal = resolve
        }),
    )

    render(
      <QualityAssessmentPanel
        sessionId="sess-1"
        imageId="img-1"
        hasScan={true}
      />,
    )
    await user.click(screen.getByRole('button', { name: /Assess quality/i }))
    await user.click(screen.getByLabelText(/Original/i))

    resolveOriginal(makeResponse({ target: 'warped', score: 99, tier: 'Excellent' }))
    await waitFor(() => {
      expect(screen.queryByText(/Excellent \(99\.0 \/ 100\)/i)).not.toBeInTheDocument()
    })
  })
})
