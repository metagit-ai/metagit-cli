import { useEffect, useRef, useState } from 'react'

import { executionStreamUrl } from '../api/executions'
import type { PublicEvent } from '../types/execution'

export type StreamMode = 'idle' | 'stream' | 'poll'

interface ExecutionStreamOptions {
  executionId: string | undefined
  cursor: string | null | undefined
  onEvent: (event: PublicEvent) => void
  onProjection: () => void
}

interface ConnectionState {
  key: string
  open: boolean
  failed: boolean
}

export function useExecutionStream({
  executionId,
  cursor,
  onEvent,
  onProjection,
}: ExecutionStreamOptions): StreamMode {
  const onEventRef = useRef(onEvent)
  const onProjectionRef = useRef(onProjection)
  const [connection, setConnection] = useState<ConnectionState | null>(null)
  const key = `${executionId ?? ''}:${cursor ?? ''}`
  const snapshot = connection?.key === key ? connection : null

  useEffect(() => {
    onEventRef.current = onEvent
    onProjectionRef.current = onProjection
  }, [onEvent, onProjection])

  useEffect(() => {
    if (!executionId || cursor === undefined || typeof EventSource === 'undefined') return
    let closed = false
    let failures = 0
    let lastCursor = cursor
    const seen = new Set<string>()
    let source: EventSource | null = null

    const markOpen = () => {
      if (!closed) setConnection({ key, open: true, failed: false })
    }

    source = new EventSource(executionStreamUrl(executionId, lastCursor))
    source.addEventListener('execution.event', (message) => {
      failures = 0
      markOpen()
      const payload = parseEvent((message as MessageEvent).data)
      if (payload === null || seen.has(payload.event_id)) return
      seen.add(payload.event_id)
      lastCursor = payload.event_id
      onEventRef.current(payload)
    })
    source.addEventListener('projection', () => {
      failures = 0
      markOpen()
      onProjectionRef.current()
    })
    source.onopen = markOpen
    source.onerror = () => {
      failures += 1
      if (failures < 3 || closed) return
      source?.close()
      if (!closed) setConnection({ key, open: false, failed: true })
    }

    return () => {
      closed = true
      source?.close()
    }
  }, [cursor, executionId, key])

  if (!executionId || cursor === undefined) return 'idle'
  if (typeof EventSource === 'undefined' || snapshot?.failed) return 'poll'
  return snapshot?.open ? 'stream' : 'idle'
}

function parseEvent(raw: unknown): PublicEvent | null {
  if (typeof raw !== 'string') return null
  try {
    const parsed = JSON.parse(raw) as PublicEvent
    if (!parsed || typeof parsed.event_id !== 'string') return null
    return parsed
  } catch {
    return null
  }
}
