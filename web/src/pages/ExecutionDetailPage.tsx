import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import {
  fetchExecution,
  fetchExecutionEvents,
  pauseExecution,
  resumeExecution,
} from '../api/executions'
import ExecutionDecisions from '../components/executions/ExecutionDecisions'
import ExecutionEvidence from '../components/executions/ExecutionEvidence'
import ExecutionProgress from '../components/executions/ExecutionProgress'
import ExecutionResources from '../components/executions/ExecutionResources'
import ExecutionStatus from '../components/executions/ExecutionStatus'
import ExecutionTimeline from '../components/executions/ExecutionTimeline'
import GitLineage from '../components/executions/GitLineage'
import ObjectiveTree from '../components/executions/ObjectiveTree'
import styles from '../components/executions/executions.module.css'
import { useExecutionStream } from '../hooks/useExecutionStream'
import { formatElapsed, mergeExecutionEvents, timelineEvents } from '../lib/executionEvents'
import type { PublicEvent } from '../types/execution'

export default function ExecutionDetailPage() {
  const { executionId = '' } = useParams()
  const queryClient = useQueryClient()
  const [eventType, setEventType] = useState('')
  const [objectiveId, setObjectiveId] = useState('')
  const [confirm, setConfirm] = useState<'pause' | 'resume' | null>(null)
  const [controlError, setControlError] = useState<string | null>(null)

  const detail = useQuery({
    queryKey: ['execution', executionId],
    queryFn: () => fetchExecution(executionId),
    enabled: executionId.length > 0,
  })

  const control = useMutation({
    mutationFn: async (action: 'pause' | 'resume') =>
      action === 'pause' ? pauseExecution(executionId) : resumeExecution(executionId),
    onSuccess: async () => {
      setConfirm(null)
      setControlError(null)
      await queryClient.invalidateQueries({ queryKey: ['execution', executionId] })
      await queryClient.invalidateQueries({ queryKey: ['execution-events', executionId] })
    },
    onError: (error: Error) => {
      setControlError(error.message)
    },
  })

  if (detail.isLoading) return <p className={styles.page}>Loading execution…</p>
  if (detail.isError) {
    return (
      <p className={`${styles.page} ${styles.error}`} role="alert">
        {detail.error instanceof Error ? detail.error.message : 'Could not load this execution.'}
        <button type="button" onClick={() => void detail.refetch()}>
          Retry
        </button>
      </p>
    )
  }
  if (!detail.data) return null

  const execution = detail.data.execution
  const summary = execution.summary
  const canPause = summary.status === 'running'
  const canResume = summary.status === 'paused'

  return (
    <div className={styles.page}>
      <p>
        <Link to="/executions">All executions</Link>
      </p>
      <header className={styles.header}>
        <div>
          <h1 className={styles.title}>{summary.name}</h1>
          <p className={styles.meta}>{summary.id}</p>
          <p>{execution.original_goal}</p>
        </div>
        <ExecutionStatus status={summary.status} />
      </header>
      <dl className={styles.facts}>
        <div>
          <dt>Runtime</dt>
          <dd>
            {summary.runtime} <span className={styles.meta}>({summary.runtime_source})</span>
          </dd>
        </div>
        <div>
          <dt>Repository</dt>
          <dd>{summary.repository}</dd>
        </div>
        <div>
          <dt>Workdir</dt>
          <dd>{summary.workdir}</dd>
        </div>
        <div>
          <dt>Created</dt>
          <dd>{summary.created_at}</dd>
        </div>
        <div>
          <dt>Started</dt>
          <dd>{execution.started_at ?? 'Unavailable'}</dd>
        </div>
        <div>
          <dt>Last activity</dt>
          <dd>{summary.updated_at}</dd>
        </div>
        <div>
          <dt>Duration</dt>
          <dd>{formatElapsed(execution.resources.elapsed_seconds, execution.resources.elapsed_available)}</dd>
        </div>
        <div>
          <dt>Active objective</dt>
          <dd>
            {summary.active_objective ?? 'Unavailable'}
            {summary.active_objective_source !== 'unavailable' ? ` (${summary.active_objective_source})` : ''}
          </dd>
        </div>
      </dl>
      {summary.active_objective_note ? <p className={styles.meta}>{summary.active_objective_note}</p> : null}
      {summary.attention_required ? (
        <p className={styles.attention}>Needs attention. {summary.attention_reasons.join('; ')}</p>
      ) : (
        <p className={styles.meta}>No attention flag</p>
      )}
      <div className={styles.actions}>
        {canPause ? (
          <button type="button" onClick={() => setConfirm('pause')}>
            Pause
          </button>
        ) : null}
        {canResume ? (
          <button type="button" onClick={() => setConfirm('resume')}>
            Resume
          </button>
        ) : null}
        {!canPause && !canResume ? <p className={styles.meta}>Pause and resume are not available in this state.</p> : null}
        {confirm ? (
          <>
            <button type="button" onClick={() => control.mutate(confirm)} disabled={control.isPending}>
              {control.isPending ? 'Saving…' : `Confirm ${confirm}`}
            </button>
            <button type="button" onClick={() => setConfirm(null)}>
              Cancel
            </button>
          </>
        ) : null}
      </div>
      {controlError ? (
        <p className={styles.error} role="alert">
          {controlError}
        </p>
      ) : null}

      <section className={styles.section}>
        <h2>Progress</h2>
        <ExecutionProgress
          reported={summary.reported_progress}
          verified={summary.verified_progress}
          estimated={summary.estimated_progress}
          available={summary.progress_available}
          policy={execution.progress_policy}
          passed={summary.passed_objectives}
          total={summary.objective_count}
        />
      </section>

      <section className={styles.section}>
        <h2>Objectives</h2>
        <ObjectiveTree
          objectives={execution.objectives}
          roots={execution.objective_roots}
          dependencyCycle={execution.dependency_cycle}
        />
      </section>

      <ExecutionEventPane
        key={`${executionId}:${eventType}:${objectiveId}`}
        executionId={executionId}
        eventType={eventType}
        objectiveId={objectiveId}
        objectiveOptions={execution.objectives.map((item) => ({ id: item.objective_id, title: item.title }))}
        onEventTypeChange={setEventType}
        onObjectiveChange={setObjectiveId}
        onError={setControlError}
      />

      <ExecutionDecisions decisions={execution.decisions} note={execution.decisions_note} />
      <ExecutionEvidence evidence={execution.evidence} />
      <GitLineage git={execution.git} />
      <ExecutionResources resources={execution.resources} />
    </div>
  )
}

function ExecutionEventPane({
  executionId,
  eventType,
  objectiveId,
  objectiveOptions,
  onEventTypeChange,
  onObjectiveChange,
  onError,
}: {
  executionId: string
  eventType: string
  objectiveId: string
  objectiveOptions: Array<{ id: string; title: string }>
  onEventTypeChange: (value: string) => void
  onObjectiveChange: (value: string) => void
  onError: (message: string) => void
}) {
  const queryClient = useQueryClient()
  const [earlier, setEarlier] = useState<PublicEvent[]>([])
  const [live, setLive] = useState<PublicEvent[]>([])
  const [pageCursor, setPageCursor] = useState<string | null | undefined>(undefined)
  const [loadingMore, setLoadingMore] = useState(false)
  const events = useQuery({
    queryKey: ['execution-events', executionId, eventType, objectiveId],
    queryFn: () =>
      fetchExecutionEvents(executionId, {
        limit: 50,
        order: 'desc',
        event: eventType || undefined,
        objective_id: objectiveId || undefined,
      }),
    enabled: executionId.length > 0,
  })
  const streamCursor = events.data
    ? ([...events.data.items].sort((left, right) => left.sequence - right.sequence).at(-1)?.event_id ?? null)
    : undefined
  const moreCursor = pageCursor === undefined ? (events.data?.next_cursor ?? null) : pageCursor
  const streamMode = useExecutionStream({
    executionId,
    cursor: streamCursor,
    onEvent: (event) => {
      if (eventType && event.event !== eventType) return
      if (objectiveId && event.objective_id !== objectiveId) return
      setLive((current) => mergeExecutionEvents(current, [event]))
    },
    onProjection: () => {
      void queryClient.invalidateQueries({ queryKey: ['execution', executionId] })
    },
  })

  useEffect(() => {
    if (streamMode !== 'poll') return
    const timer = window.setInterval(() => {
      void queryClient.invalidateQueries({ queryKey: ['execution', executionId] })
      void queryClient.invalidateQueries({ queryKey: ['execution-events', executionId, eventType, objectiveId] })
    }, 5000)
    return () => window.clearInterval(timer)
  }, [eventType, executionId, objectiveId, queryClient, streamMode])

  const visibleEvents = useMemo(
    () => timelineEvents([...(events.data?.items ?? []), ...earlier], live),
    [earlier, events.data?.items, live],
  )

  async function loadEarlier() {
    if (!moreCursor) return
    setLoadingMore(true)
    try {
      const page = await fetchExecutionEvents(executionId, {
        limit: 50,
        order: 'desc',
        cursor: moreCursor,
        event: eventType || undefined,
        objective_id: objectiveId || undefined,
      })
      setEarlier((current) => mergeExecutionEvents(current, page.items))
      setPageCursor(page.next_cursor)
    } catch (error) {
      onError(error instanceof Error ? error.message : 'Could not load earlier events.')
    } finally {
      setLoadingMore(false)
    }
  }

  return (
    <section className={styles.section}>
      <h2>Event history</h2>
      <p className={styles.meta}>Live updates: {streamMode === 'poll' ? 'polling every 5 seconds' : streamMode}</p>
      {events.isLoading ? <p>Loading events…</p> : null}
      {events.isError ? (
        <p className={styles.error} role="alert">
          {events.error instanceof Error ? events.error.message : 'Could not load events.'}
        </p>
      ) : null}
      <ExecutionTimeline
        events={visibleEvents}
        eventType={eventType}
        objectiveId={objectiveId}
        objectiveOptions={objectiveOptions}
        onEventTypeChange={onEventTypeChange}
        onObjectiveChange={onObjectiveChange}
        hasMore={Boolean(moreCursor)}
        onLoadMore={() => void loadEarlier()}
        loadingMore={loadingMore}
      />
    </section>
  )
}
