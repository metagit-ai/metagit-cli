export interface TimelineEvent {
  event_id: string
  sequence: number
  timestamp: string
}

export function mergeExecutionEvents<T extends { event_id: string }>(current: T[], incoming: T[]): T[] {
  const seen = new Set(current.map((item) => item.event_id))
  const merged = [...current]
  for (const item of incoming) {
    if (seen.has(item.event_id)) continue
    seen.add(item.event_id)
    merged.push(item)
  }
  return merged
}

export function timelineEvents<T extends TimelineEvent>(stored: T[], live: T[]): T[] {
  const merged = mergeExecutionEvents(stored, live)
  return [...merged].sort((left, right) => {
    if (left.sequence !== right.sequence) return left.sequence - right.sequence
    if (left.timestamp !== right.timestamp) return left.timestamp < right.timestamp ? -1 : 1
    if (left.event_id === right.event_id) return 0
    return left.event_id < right.event_id ? -1 : 1
  })
}

export function formatRatio(value: number | null, available: boolean): string {
  if (!available || value === null) return 'Unavailable'
  const percent = Math.round(value * 1000) / 10
  return `${percent}%`
}

export function formatElapsed(seconds: number | null, available: boolean): string {
  if (!available || seconds === null) return 'Unavailable'
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  const rest = seconds % 60
  if (hours > 0) return `${hours}h ${minutes}m`
  if (minutes > 0) return `${minutes}m ${rest}s`
  return `${rest}s`
}

const STATUS_LABELS: Record<string, string> = {
  draft: 'Draft',
  initializing: 'Initializing',
  planning: 'Planning',
  ready: 'Ready',
  running: 'Running',
  awaiting_approval: 'Awaiting approval',
  blocked: 'Blocked',
  paused: 'Paused',
  validating: 'Validating',
  finalizing: 'Finalizing',
  failed: 'Failed',
  completed: 'Completed',
  cancelled: 'Cancelled',
  pending: 'Pending',
  handoff_pending: 'Handoff pending',
  passed: 'Passed',
  skipped: 'Skipped',
  superseded: 'Superseded',
}

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status
}
