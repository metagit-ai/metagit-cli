import { act, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useExecutionStream } from './useExecutionStream'
import type { PublicEvent } from '../types/execution'

class FakeEventSource {
  static instances: FakeEventSource[] = []
  url: string
  onerror: (() => void) | null = null
  onopen: (() => void) | null = null
  private listeners = new Map<string, Array<(event: MessageEvent) => void>>()

  constructor(url: string) {
    this.url = url
    FakeEventSource.instances.push(this)
  }

  addEventListener(type: string, listener: (event: MessageEvent) => void) {
    const current = this.listeners.get(type) ?? []
    current.push(listener)
    this.listeners.set(type, current)
  }

  emit(type: string, data: unknown) {
    for (const listener of this.listeners.get(type) ?? []) {
      listener({ data: JSON.stringify(data) } as MessageEvent)
    }
  }

  fail() {
    this.onerror?.()
  }

  close() {
    this.onopen = null
  }
}

function Probe({ cursor }: { cursor: string | null }) {
  const [seen, setSeen] = useState<string[]>([])
  const mode = useExecutionStream({
    executionId: 'EX-1',
    cursor,
    onEvent: (event: PublicEvent) => setSeen((current) => [...current, event.event_id]),
    onProjection: () => undefined,
  })
  return (
    <div>
      <span>{mode}</span>
      <span>{seen.join(',')}</span>
    </div>
  )
}

describe('useExecutionStream', () => {
  afterEach(() => {
    FakeEventSource.instances = []
    vi.unstubAllGlobals()
  })

  it('ignores a replayed event and falls back to polling after repeated errors', () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    render(<Probe cursor="evt-0" />)
    const source = FakeEventSource.instances[0]
    expect(source.url).toContain('cursor=evt-0')
    const event = {
      sequence: 1,
      event_id: 'evt-1',
      execution_id: 'EX-1',
      event: 'execution.paused',
      timestamp: '2026-12-07T10:00:00Z',
      actor: 'web',
      objective_id: null,
      from_state: 'running',
      to_state: 'paused',
      payload: {},
      causation_id: null,
    }
    act(() => {
      source.emit('execution.event', event)
      source.emit('execution.event', event)
    })
    expect(screen.getByText('evt-1')).toBeInTheDocument()
    act(() => {
      source.fail()
      source.fail()
      source.fail()
    })
    expect(screen.getByText('poll')).toBeInTheDocument()
  })
})
