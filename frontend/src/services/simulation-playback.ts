import type { SimFrame } from './simulation-api'

// Keep the slider in frame units while playback follows simulation timestamps.
export function advancePlayback(frames: SimFrame[], position: number, elapsed: number) {
  let index = Math.floor(position)
  const start = frames[index]
  if (!start) return Math.max(0, frames.length - 1)
  const target = start.t + (position - index) * ((frames[index + 1]?.t ?? start.t) - start.t) + elapsed
  while (index + 1 < frames.length && frames[index + 1]!.t <= target) index++
  const next = frames[index + 1]
  if (!next) return index
  const time = frames[index]!.t
  return index + (target - time) / (next.t - time)
}

export function agentPose(x: number, z: number, next: SimFrame['agents'][number] | undefined, alpha: number) {
  const dx = next ? next[1] - x : 0
  const dz = next ? next[2] - z : 0
  return { x: x + dx * alpha, z: z + dz * alpha, dx, dz }
}

// Topology snapshots are sparse. An empty snapshot means there is no route.
export function flowAt(frames: SimFrame[], index: number, initial: NonNullable<SimFrame['flowVectors']>) {
  for (let i = index; i >= 0; i--) {
    const vectors = frames[i]?.flowVectors
    if (vectors) return vectors
  }
  return initial
}
