import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import type { CornerPoint, DetectResponse } from '../../types/api'
import { clampCorner, nudgeCorner, validateQuad } from '../../utils/geometry'

export interface DetectionOverlayProps {
  detection?: DetectResponse | null
  corners?: CornerPoint[] | null
  imageWidth: number
  imageHeight: number
  editable?: boolean
  activeCornerIndex?: number | null
  onSelectCorner?: (index: number) => void
  onCornersChange?: (corners: CornerPoint[], pushHistory?: boolean) => void
  onDragStateChange?: (index: number | null, point: CornerPoint | null) => void
}

const CORNER_LABELS = ['1: TL', '2: TR', '3: BR', '4: BL'] as const

function clientToImagePoint(
  svg: SVGSVGElement,
  clientX: number,
  clientY: number,
  imageWidth: number,
  imageHeight: number,
): CornerPoint {
  // Prefer SVG inverse screen CTM so CSS transform scale/pan and
  // preserveAspectRatio="xMidYMid meet" map accurately to source pixels.
  if (typeof svg.createSVGPoint === 'function' && typeof svg.getScreenCTM === 'function') {
    const ctm = svg.getScreenCTM()
    if (ctm) {
      const pt = svg.createSVGPoint()
      pt.x = clientX
      pt.y = clientY
      const transformed = pt.matrixTransform(ctm.inverse())
      return clampCorner([transformed.x, transformed.y], imageWidth, imageHeight)
    }
  }
  const rect = svg.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) {
    return [0, 0]
  }
  const x = ((clientX - rect.left) / rect.width) * imageWidth
  const y = ((clientY - rect.top) / rect.height) * imageHeight
  return clampCorner([x, y], imageWidth, imageHeight)
}

export default function DetectionOverlay({
  detection = null,
  corners = null,
  imageWidth,
  imageHeight,
  editable = false,
  activeCornerIndex = null,
  onSelectCorner,
  onCornersChange,
  onDragStateChange,
}: DetectionOverlayProps) {
  const svgRef = useRef<SVGSVGElement | null>(null)
  const dragIndexRef = useRef<number | null>(null)
  const dragSnapshotRef = useRef<CornerPoint[] | null>(null)
  const [draggingIndex, setDraggingIndex] = useState<number | null>(null)

  const displayCorners = corners ?? detection?.corners ?? null

  if (
    imageWidth <= 0 ||
    imageHeight <= 0 ||
    !displayCorners ||
    displayCorners.length !== 4
  ) {
    return null
  }

  const validation = editable
    ? validateQuad(displayCorners, imageWidth, imageHeight)
    : { valid: true, reason: null }

  const isAuto = detection?.auto_detected ?? true
  const isInvalid = editable && !validation.valid
  const strokeColor = isInvalid
    ? '#dc2626'
    : isAuto
      ? '#2563eb'
      : '#d97706'
  const fillColor = isInvalid
    ? 'rgba(220, 38, 38, 0.16)'
    : isAuto
      ? 'rgba(37, 99, 235, 0.14)'
      : 'rgba(217, 119, 6, 0.14)'

  const pointsAttr = displayCorners.map(([x, y]) => `${x},${y}`).join(' ')
  const radius = Math.max(8, Math.min(imageWidth, imageHeight) * 0.02)
  const hitRadius = radius * 1.9
  const strokeWidth = Math.max(2, Math.min(imageWidth, imageHeight) * 0.004)
  const fontSize = Math.max(12, Math.min(imageWidth, imageHeight) * 0.022)

  const handlePointerDown = (
    index: number,
    event: PointerEvent<SVGGElement>,
  ) => {
    if (!editable || !onCornersChange) {
      return
    }
    event.stopPropagation()
    event.preventDefault()
    dragIndexRef.current = index
    dragSnapshotRef.current = displayCorners.map(([x, y]) => [x, y])
    setDraggingIndex(index)
    onSelectCorner?.(index)
    onDragStateChange?.(index, displayCorners[index])
    if (typeof event.currentTarget.setPointerCapture === 'function') {
      try {
        event.currentTarget.setPointerCapture(event.pointerId)
      } catch {
        // Ignore in synthetic jsdom environments.
      }
    }
  }

  const handlePointerMove = (
    index: number,
    event: PointerEvent<SVGGElement>,
  ) => {
    if (!editable || !onCornersChange || dragIndexRef.current !== index || !svgRef.current) {
      return
    }
    event.stopPropagation()
    const mapped = clientToImagePoint(
      svgRef.current,
      event.clientX,
      event.clientY,
      imageWidth,
      imageHeight,
    )
    const next = displayCorners.map((pt, i) => (i === index ? mapped : pt))
    onCornersChange(next, false)
    onDragStateChange?.(index, mapped)
  }

  const handlePointerUp = (
    index: number,
    event: PointerEvent<SVGGElement>,
  ) => {
    if (dragIndexRef.current !== index) {
      return
    }
    event.stopPropagation()
    dragIndexRef.current = null
    setDraggingIndex(null)
    onDragStateChange?.(null, null)
    // Commit single undo snapshot representing the whole drag operation.
    if (dragSnapshotRef.current && onCornersChange) {
      onCornersChange(displayCorners, true)
    }
    dragSnapshotRef.current = null
  }

  const handleKeyDown = (index: number, event: KeyboardEvent<SVGGElement>) => {
    if (!editable || !onCornersChange) {
      return
    }
    const step = event.shiftKey ? 5 : 1
    let dx = 0
    let dy = 0
    if (event.key === 'ArrowLeft') dx = -step
    else if (event.key === 'ArrowRight') dx = step
    else if (event.key === 'ArrowUp') dy = -step
    else if (event.key === 'ArrowDown') dy = step
    else return

    event.preventDefault()
    event.stopPropagation()
    onSelectCorner?.(index)
    onCornersChange(
      nudgeCorner(displayCorners, index, dx, dy, imageWidth, imageHeight),
      true,
    )
  }

  const ariaLabel = isInvalid
    ? `Invalid document boundary: ${validation.reason}`
    : detection
      ? detection.auto_detected
        ? `Detected document boundary (${Math.round(detection.confidence * 100)}% confidence)`
        : 'Fallback document boundary (automatic detection uncertain)'
      : 'Manual document boundary'

  return (
    <>
      <svg
        ref={svgRef}
        role="img"
        aria-label={ariaLabel}
        viewBox={`0 0 ${imageWidth} ${imageHeight}`}
        preserveAspectRatio="xMidYMid meet"
        data-invalid={isInvalid ? 'true' : 'false'}
        className={`absolute inset-0 h-full w-full select-none ${
          editable ? 'pointer-events-auto' : 'pointer-events-none'
        }`}
      >
        <polygon
          points={pointsAttr}
          fill={fillColor}
          stroke={strokeColor}
          strokeWidth={strokeWidth}
          strokeDasharray={
            !isInvalid && isAuto
              ? undefined
              : `${strokeWidth * 4} ${strokeWidth * 2}`
          }
          className="pointer-events-none"
        />
        {displayCorners.map(([x, y], index) => {
          const label = CORNER_LABELS[index] ?? `${index + 1}`
          const isSelected = activeCornerIndex === index || draggingIndex === index
          return (
            <g
              key={label}
              role={editable ? 'button' : undefined}
              tabIndex={editable ? 0 : undefined}
              aria-label={
                editable
                  ? `Corner ${label} at (${Math.round(x)}, ${Math.round(y)}). Drag or use arrow keys to adjust.`
                  : undefined
              }
              data-corner-index={index}
              onPointerDown={(e) => handlePointerDown(index, e)}
              onPointerMove={(e) => handlePointerMove(index, e)}
              onPointerUp={(e) => handlePointerUp(index, e)}
              onPointerCancel={(e) => handlePointerUp(index, e)}
              onKeyDown={(e) => handleKeyDown(index, e)}
              style={editable ? { touchAction: 'none', cursor: 'grab' } : undefined}
              className={editable ? 'outline-none focus-visible:opacity-100' : undefined}
            >
              {editable && (
                <circle
                  cx={x}
                  cy={y}
                  r={hitRadius}
                  fill="transparent"
                />
              )}
              <circle
                cx={x}
                cy={y}
                r={isSelected ? radius * 1.18 : radius}
                fill={strokeColor}
                stroke={isSelected ? '#fde047' : '#ffffff'}
                strokeWidth={Math.max(1.5, strokeWidth * (isSelected ? 0.9 : 0.6))}
              />
              <text
                x={x}
                y={y}
                textAnchor="middle"
                dominantBaseline="central"
                fill="#ffffff"
                fontSize={fontSize}
                fontWeight={700}
                className="pointer-events-none select-none"
              >
                {index + 1}
              </text>
            </g>
          )
        })}
      </svg>
      {isInvalid && (
        <div
          role="alert"
          className="pointer-events-none absolute top-2 left-2 rounded-md bg-red-600/95 px-2.5 py-1 text-xs font-medium text-white shadow"
        >
          {validation.reason}
        </div>
      )}
    </>
  )
}
