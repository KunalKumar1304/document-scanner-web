import type { CornerPoint } from '../types/api'

const MIN_QUAD_AREA = 100
const MIN_CROSS_MAG = 1e-6

/** Clamp a single [x, y] coordinate inside [0..W-1, 0..H-1]. */
export function clampCorner(
  point: CornerPoint,
  width: number,
  height: number,
): CornerPoint {
  const maxX = Math.max(0, width - 1)
  const maxY = Math.max(0, height - 1)
  const x = Math.round(Math.min(maxX, Math.max(0, point[0])) * 100) / 100
  const y = Math.round(Math.min(maxY, Math.max(0, point[1])) * 100) / 100
  return [x, y]
}

/** Return exact full-frame corners [TL, TR, BR, BL]. */
export function buildFullFrameCorners(
  width: number,
  height: number,
): CornerPoint[] {
  const maxX = Math.max(0, width - 1)
  const maxY = Math.max(0, height - 1)
  return [
    [0, 0],
    [maxX, 0],
    [maxX, maxY],
    [0, maxY],
  ]
}

/** Return 10% inset corners [TL, TR, BR, BL]. */
export function buildInsetCorners(
  width: number,
  height: number,
  ratio = 0.1,
): CornerPoint[] {
  const dx = Math.round(Math.max(0, width - 1) * ratio)
  const dy = Math.round(Math.max(0, height - 1) * ratio)
  const maxX = Math.max(0, width - 1)
  const maxY = Math.max(0, height - 1)
  return [
    [dx, dy],
    [maxX - dx, dy],
    [maxX - dx, maxY - dy],
    [dx, maxY - dy],
  ]
}

/** Compute polygon area via shoelace formula. */
export function polygonArea(corners: CornerPoint[]): number {
  let sum = 0
  for (let i = 0; i < corners.length; i += 1) {
    const [x1, y1] = corners[i]
    const [x2, y2] = corners[(i + 1) % corners.length]
    sum += x1 * y2 - x2 * y1
  }
  return Math.abs(sum) * 0.5
}

export interface QuadValidationResult {
  valid: boolean
  reason: string | null
}

/** Mirror backend F102 validation: bounds, finite, non-degenerate, strictly convex. */
export function validateQuad(
  corners: CornerPoint[],
  width: number,
  height: number,
): QuadValidationResult {
  if (corners.length !== 4) {
    return { valid: false, reason: 'Exactly 4 corners are required.' }
  }

  for (let i = 0; i < 4; i += 1) {
    const [x, y] = corners[i]
    if (!Number.isFinite(x) || !Number.isFinite(y)) {
      return { valid: false, reason: 'All corner coordinates must be finite numbers.' }
    }
    if (x < 0 || y < 0 || x > width - 1 || y > height - 1) {
      return {
        valid: false,
        reason: `Corner ${i + 1} is outside image bounds (0–${width - 1}, 0–${height - 1}).`,
      }
    }
  }

  // Verify strict convexity & no self-intersection via consistent cross-product sign.
  let sign = 0
  for (let i = 0; i < 4; i += 1) {
    const a = corners[i]
    const b = corners[(i + 1) % 4]
    const c = corners[(i + 2) % 4]
    const abx = b[0] - a[0]
    const aby = b[1] - a[1]
    const bcx = c[0] - b[0]
    const bcy = c[1] - b[1]
    const cross = abx * bcy - aby * bcx
    if (Math.abs(cross) < MIN_CROSS_MAG) {
      return { valid: false, reason: 'Corners cannot be collinear or duplicated.' }
    }
    const currSign = cross > 0 ? 1 : -1
    if (sign === 0) {
      sign = currSign
    } else if (currSign !== sign) {
      return {
        valid: false,
        reason: 'Boundary must be convex and must not self-intersect.',
      }
    }
  }

  if (polygonArea(corners) < MIN_QUAD_AREA) {
    return { valid: false, reason: 'Selected document area is too small.' }
  }

  return { valid: true, reason: null }
}

/** Return a new corner array with one vertex nudged and clamped to image bounds. */
export function nudgeCorner(
  corners: CornerPoint[],
  index: number,
  dx: number,
  dy: number,
  width: number,
  height: number,
): CornerPoint[] {
  return corners.map((pt, i) =>
    i === index ? clampCorner([pt[0] + dx, pt[1] + dy], width, height) : pt,
  )
}

/** Compare two 4-corner arrays within tolerance. */
export function cornersEqual(
  a: CornerPoint[] | null,
  b: CornerPoint[] | null,
  eps = 0.01,
): boolean {
  if (a === b) return true
  if (!a || !b || a.length !== b.length) return false
  for (let i = 0; i < a.length; i += 1) {
    if (Math.abs(a[i][0] - b[i][0]) > eps || Math.abs(a[i][1] - b[i][1]) > eps) {
      return false
    }
  }
  return true
}

/** Normalize any angle in degrees to half-open [-180, 180) range. */
export function normalizeRotationDeg(deg: number): number {
  let angle = ((deg + 180) % 360 + 360) % 360 - 180
  if (angle >= 180) {
    angle -= 360
  }
  return Math.round(angle * 100) / 100
}
