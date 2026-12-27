import { useEffect, useRef } from 'react'
import type { CornerPoint } from '../../types/api'

export interface MagnifierLoupeProps {
  imageElement: HTMLImageElement | null
  point: CornerPoint | null
  imageWidth: number
  imageHeight: number
  zoom?: number // 2..4 (default 3)
  visible: boolean
}

const LOUPE_SIZE_PX = 128

/**
 * Offset 2x–4x (default 3x) magnifier loupe rendered over the active corner
 * during pointer drag so the vertex remains unobstructed (SRS v1.3 F46).
 */
export default function MagnifierLoupe({
  imageElement,
  point,
  imageWidth,
  imageHeight,
  zoom = 3,
  visible,
}: MagnifierLoupeProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const clampedZoom = Math.min(4, Math.max(2, zoom))

  useEffect(() => {
    if (!visible || !point || !imageElement || !canvasRef.current) {
      return
    }
    const ctx = canvasRef.current.getContext?.('2d')
    if (!ctx) {
      return
    }
    const natW = imageElement.naturalWidth || imageWidth
    const natH = imageElement.naturalHeight || imageHeight
    if (natW <= 0 || natH <= 0) {
      return
    }
    const srcSpan = LOUPE_SIZE_PX / clampedZoom
    const half = srcSpan / 2
    const sx = point[0] - half
    const sy = point[1] - half

    ctx.clearRect(0, 0, LOUPE_SIZE_PX, LOUPE_SIZE_PX)
    ctx.fillStyle = '#0f172a'
    ctx.fillRect(0, 0, LOUPE_SIZE_PX, LOUPE_SIZE_PX)
    try {
      ctx.drawImage(
        imageElement,
        sx,
        sy,
        srcSpan,
        srcSpan,
        0,
        0,
        LOUPE_SIZE_PX,
        LOUPE_SIZE_PX,
      )
    } catch {
      // Ignore cross-origin/unloaded canvas draw issues safely.
    }

    // Center crosshair
    const mid = LOUPE_SIZE_PX / 2
    ctx.strokeStyle = 'rgba(37, 99, 235, 0.95)'
    ctx.lineWidth = 1.5
    ctx.beginPath()
    ctx.moveTo(mid - 14, mid)
    ctx.lineTo(mid + 14, mid)
    ctx.moveTo(mid, mid - 14)
    ctx.lineTo(mid, mid + 14)
    ctx.stroke()
  }, [visible, point, imageElement, imageWidth, imageHeight, clampedZoom])

  if (!visible || !point) {
    return null
  }

  // Flip loupe horizontally/vertically away from active corner near viewport edges.
  const placeRight = point[0] < imageWidth * 0.5
  const placeBottom = point[1] < imageHeight * 0.5

  return (
    <div
      data-testid="magnifier-loupe"
      aria-hidden="true"
      className={`pointer-events-none absolute z-20 flex flex-col items-center gap-1 rounded-xl border border-slate-300 bg-white/95 p-1.5 shadow-lg dark:border-slate-600 dark:bg-slate-900/95 ${
        placeRight ? 'right-3' : 'left-3'
      } ${placeBottom ? 'bottom-3' : 'top-3'}`}
    >
      <canvas
        ref={canvasRef}
        width={LOUPE_SIZE_PX}
        height={LOUPE_SIZE_PX}
        className="h-32 w-32 rounded-lg border border-slate-200 dark:border-slate-700"
      />
      <span className="font-mono text-[11px] font-medium text-slate-700 dark:text-slate-200">
        {clampedZoom}× · ({Math.round(point[0])}, {Math.round(point[1])})
      </span>
    </div>
  )
}
