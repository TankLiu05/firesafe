import type { PlanData, PlanPoint, PlanWindowElement } from '../types/building-model'

export interface WindowEligibility {
  eligible: boolean
  reason: string | null
}

function segmentsIntersect(a1: PlanPoint, a2: PlanPoint, b1: PlanPoint, b2: PlanPoint): boolean {
  const ccw = (p1: PlanPoint, p2: PlanPoint, p3: PlanPoint) =>
    (p3.z - p1.z) * (p2.x - p1.x) > (p2.z - p1.z) * (p3.x - p1.x)
  return ccw(a1, b1, b2) !== ccw(a2, b1, b2) && ccw(a1, a2, b1) !== ccw(a1, a2, b2)
}

function inferExteriorByRays(win: PlanWindowElement, plan: PlanData): boolean {
  if (typeof win.isExterior === 'boolean') return win.isExterior
  const span = Math.max(
    20,
    plan.bounds.maxX - plan.bounds.minX,
    plan.bounds.maxZ - plan.bounds.minZ,
  ) + 2
  const nx = Math.sin(win.rotationY)
  const nz = Math.cos(win.rotationY)

  const wallEdges = plan.walls
    .map((wall) => wall.polygon)
    .filter((poly) => poly.length >= 2)

  const checkSideClear = (sign: number): boolean => {
    const start: PlanPoint = { x: win.x + sign * nx * 0.45, z: win.z + sign * nz * 0.45 }
    const end: PlanPoint = { x: win.x + sign * nx * span, z: win.z + sign * nz * span }
    for (const poly of wallEdges) {
      for (let i = 0; i < poly.length; i += 1) {
        const p1 = poly[i]
        const p2 = poly[(i + 1) % poly.length]
        if (segmentsIntersect(start, end, p1, p2)) return false
      }
    }
    return true
  }

  return checkSideClear(1) || checkSideClear(-1)
}

export function evaluateWindowEscape(
  win: PlanWindowElement,
  plan: PlanData | null,
  floorLevel = 1,
): WindowEligibility {
  if (floorLevel >= 3) {
    return { eligible: false, reason: '三层及以上高层禁止设破窗逃生' }
  }
  if (win.escapeEligible === false && win.ineligibleReason) {
    return { eligible: false, reason: win.ineligibleReason }
  }
  if (plan && !inferExteriorByRays(win, plan)) {
    return { eligible: false, reason: '室内隔断/采光窗，无法直通室外' }
  }
  if (win.width < 1.1) {
    return { eligible: false, reason: `净宽不足 1.10m（当前 ${win.width.toFixed(2)}m）` }
  }
  const sill = win.sillHeight ?? 0.9
  if (sill > 1.25) {
    return { eligible: false, reason: `窗台过高（${sill.toFixed(2)}m > 1.25m）` }
  }
  return { eligible: true, reason: null }
}
