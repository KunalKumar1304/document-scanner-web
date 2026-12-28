import StatusBadge, { type StatusBadgeTone } from '../ui/StatusBadge'

export interface QualityScoreBadgeProps {
  score: number | null
  tier: string
  isProvisional: boolean
  isCalibrated: boolean
}

function tierTone(tier: string): StatusBadgeTone {
  switch (tier) {
    case 'Excellent':
    case 'Good':
      return 'ready'
    case 'Fair':
      return 'not_ready'
    case 'Poor':
      return 'error'
    default:
      return 'neutral'
  }
}

export default function QualityScoreBadge({
  score,
  tier,
  isProvisional,
  isCalibrated,
}: QualityScoreBadgeProps) {
  const scoreLabel =
    score === null ? 'Indeterminate' : `${score.toFixed(1)} / 100`
  const calibrationLabel =
    isProvisional || !isCalibrated
      ? 'Provisional · Uncalibrated'
      : 'Calibrated'

  return (
    <div className="flex flex-wrap items-center gap-2">
      <StatusBadge tone={tierTone(tier)} label={`${tier} (${scoreLabel})`} />
      <StatusBadge tone="neutral" label={calibrationLabel} />
    </div>
  )
}
