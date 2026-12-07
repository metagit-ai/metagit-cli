import { describe, expect, it } from 'vitest'

import { formatRatio, mergeExecutionEvents, timelineEvents } from './executionEvents'

describe('execution event timeline', () => {
  it('drops a duplicate event id and orders by sequence', () => {
    const stored = [
      { event_id: 'evt-2', sequence: 2, timestamp: '2026-12-07T10:02:00Z' },
      { event_id: 'evt-1', sequence: 1, timestamp: '2026-12-07T10:01:00Z' },
    ]
    const live = [
      { event_id: 'evt-2', sequence: 2, timestamp: '2026-12-07T10:02:00Z' },
      { event_id: 'evt-3', sequence: 3, timestamp: '2026-12-07T10:03:00Z' },
    ]
    expect(mergeExecutionEvents(stored, live).map((item) => item.event_id)).toEqual(['evt-2', 'evt-1', 'evt-3'])
    expect(timelineEvents(stored, live).map((item) => item.event_id)).toEqual(['evt-1', 'evt-2', 'evt-3'])
  })

  it('shows unavailable progress instead of zero when the ratio is missing', () => {
    expect(formatRatio(null, false)).toBe('Unavailable')
    expect(formatRatio(0, true)).toBe('0%')
    expect(formatRatio(0.5, true)).toBe('50%')
  })
})
