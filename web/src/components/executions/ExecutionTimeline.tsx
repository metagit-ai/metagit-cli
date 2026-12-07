import { useState } from 'react'

import { statusLabel } from '../../lib/executionEvents'
import type { PublicEvent } from '../../types/execution'
import styles from './executions.module.css'

interface ExecutionTimelineProps {
  events: PublicEvent[]
  eventType: string
  objectiveId: string
  objectiveOptions: Array<{ id: string; title: string }>
  onEventTypeChange: (value: string) => void
  onObjectiveChange: (value: string) => void
  hasMore: boolean
  onLoadMore: () => void
  loadingMore: boolean
}

const EVENT_TYPES = [
  'execution.created',
  'execution.initialized',
  'execution.plan.created',
  'execution.started',
  'execution.paused',
  'execution.resumed',
  'execution.blocked',
  'execution.completed',
  'execution.failed',
  'execution.cancelled',
  'execution.state.changed',
  'objective.created',
  'objective.state.changed',
]

export default function ExecutionTimeline({
  events,
  eventType,
  objectiveId,
  objectiveOptions,
  onEventTypeChange,
  onObjectiveChange,
  hasMore,
  onLoadMore,
  loadingMore,
}: ExecutionTimelineProps) {
  const [openId, setOpenId] = useState<string | null>(null)
  return (
    <div className={styles.section}>
      <div className={styles.filters}>
        <label>
          Event type
          <select value={eventType} onChange={(event) => onEventTypeChange(event.target.value)}>
            <option value="">All</option>
            {EVENT_TYPES.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </label>
        <label>
          Objective
          <select value={objectiveId} onChange={(event) => onObjectiveChange(event.target.value)}>
            <option value="">All</option>
            {objectiveOptions.map((item) => (
              <option key={item.id} value={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
      </div>
      {events.length === 0 ? <p className={styles.meta}>No durable events match this filter.</p> : null}
      <ol className={styles.timeline}>
        {events.map((item) => {
          const open = openId === item.event_id
          return (
            <li key={item.event_id} className={styles.event}>
              <div className={styles.eventHeader}>
                <time dateTime={item.timestamp}>{item.timestamp}</time>
                <strong>{item.event}</strong>
                <span>{item.actor}</span>
              </div>
              <p className={styles.meta}>
                {item.objective_id ? `Objective ${item.objective_id}` : 'No objective'}
                {item.from_state || item.to_state
                  ? ` · ${item.from_state ? statusLabel(item.from_state) : 'unset'} → ${item.to_state ? statusLabel(item.to_state) : 'unset'}`
                  : ''}
              </p>
              <button
                type="button"
                className={styles.textButton}
                aria-expanded={open}
                onClick={() => setOpenId(open ? null : item.event_id)}
              >
                {open ? 'Hide payload' : 'Show payload'}
              </button>
              {open ? <pre className={styles.payload}>{JSON.stringify(item.payload, null, 2)}</pre> : null}
            </li>
          )
        })}
      </ol>
      {hasMore ? (
        <button type="button" onClick={onLoadMore} disabled={loadingMore}>
          {loadingMore ? 'Loading earlier events…' : 'Load earlier events'}
        </button>
      ) : null}
    </div>
  )
}
