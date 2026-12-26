import type { DetectResponse } from '../../types/api'

export interface DetectionOverlayProps {
  detection: DetectResponse
  imageWidth: number
  imageHeight: number
}

const CORNER_LABELS = ['1: TL', '2: TR', '3: BR', '4: BL'] as const

export default function DetectionOverlay({
  detection,
  imageWidth,
  imageHeight,
}: DetectionOverlayProps) {
  if (
    imageWidth <= 0 ||
    imageHeight <= 0 ||
    detection.corners.length !== 4
  ) {
    return null
  }

  const pointsAttr = detection.corners
    .map(([x, y]) => `${x},${y}`)
    .join(' ')
  const strokeColor = detection.auto_detected ? '#2563eb' : '#d97706'
  const fillColor = detection.auto_detected
    ? 'rgba(37, 99, 235, 0.14)'
    : 'rgba(217, 119, 6, 0.14)'
  const radius = Math.max(8, Math.min(imageWidth, imageHeight) * 0.018)
  const strokeWidth = Math.max(2, Math.min(imageWidth, imageHeight) * 0.004)
  const fontSize = Math.max(12, Math.min(imageWidth, imageHeight) * 0.022)

  return (
    <svg
      role="img"
      aria-label={
        detection.auto_detected
          ? `Detected document boundary (${Math.round(detection.confidence * 100)}% confidence)`
          : 'Fallback document boundary (automatic detection uncertain)'
      }
      viewBox={`0 0 ${imageWidth} ${imageHeight}`}
      preserveAspectRatio="xMidYMid meet"
      className="pointer-events-none absolute inset-0 h-full w-full"
    >
      <polygon
        points={pointsAttr}
        fill={fillColor}
        stroke={strokeColor}
        strokeWidth={strokeWidth}
        strokeDasharray={detection.auto_detected ? undefined : `${strokeWidth * 4} ${strokeWidth * 2}`}
      />
      {detection.corners.map(([x, y], index) => {
        const label = CORNER_LABELS[index] ?? `${index + 1}`
        return (
          <g key={label}>
            <circle
              cx={x}
              cy={y}
              r={radius}
              fill={strokeColor}
              stroke="#ffffff"
              strokeWidth={Math.max(1.5, strokeWidth * 0.6)}
            />
            <text
              x={x}
              y={y}
              textAnchor="middle"
              dominantBaseline="central"
              fill="#ffffff"
              fontSize={fontSize}
              fontWeight={700}
            >
              {index + 1}
            </text>
          </g>
        )
      })}
    </svg>
  )
}
