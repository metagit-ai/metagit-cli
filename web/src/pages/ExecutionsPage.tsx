import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'

import { fetchExecutions } from '../api/executions'
import ExecutionProgress from '../components/executions/ExecutionProgress'
import ExecutionStatus from '../components/executions/ExecutionStatus'
import styles from '../components/executions/executions.module.css'
import type { ExecutionListFilters } from '../types/execution'

const STATUS_OPTIONS = [
  'draft',
  'initializing',
  'planning',
  'ready',
  'running',
  'awaiting_approval',
  'blocked',
  'paused',
  'validating',
  'finalizing',
  'failed',
  'completed',
  'cancelled',
]

export default function ExecutionsPage() {
  const [status, setStatus] = useState('')
  const [runtime, setRuntime] = useState('')
  const [createdAfter, setCreatedAfter] = useState('')
  const [createdBefore, setCreatedBefore] = useState('')
  const [updatedAfter, setUpdatedAfter] = useState('')
  const [attentionOnly, setAttentionOnly] = useState(false)
  const [sort, setSort] = useState<ExecutionListFilters['sort']>('recent')

  const filters = useMemo<ExecutionListFilters>(
    () => ({
      status: status || undefined,
      runtime: runtime || undefined,
      created_after: createdAfter || undefined,
      created_before: createdBefore || undefined,
      updated_after: updatedAfter || undefined,
      attention_required: attentionOnly ? true : undefined,
      sort,
      limit: 50,
    }),
    [attentionOnly, createdAfter, createdBefore, runtime, sort, status, updatedAfter],
  )

  const query = useQuery({
    queryKey: ['executions', filters],
    queryFn: () => fetchExecutions(filters),
    refetchInterval: 5000,
  })

  const counts = query.data?.counts
  const profiles = counts?.profiles ?? []

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <div>
          <h1 className={styles.title}>Executions</h1>
          <p className={styles.subtitle}>
            Durable executions from the workspace store. Runtime identity is the stored profile.
          </p>
        </div>
      </header>

      {counts ? (
        <section className={styles.counts} aria-label="Execution counts">
          <Count label="Active" value={counts.active} />
          <Count label="Paused" value={counts.paused} />
          <Count label="Blocked" value={counts.blocked} />
          <Count label="Completed" value={counts.completed} />
          <Count label="Failed" value={counts.failed} />
          <Count label="Needs attention" value={counts.attention_required} />
        </section>
      ) : null}
      {query.data ? <p className={styles.meta}>{query.data.attention_rule}</p> : null}

      <form className={styles.filters}>
        <label>
          Status
          <select aria-label="Status" value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="">All</option>
            {STATUS_OPTIONS.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </label>
        <label>
          Runtime
          <select aria-label="Runtime" value={runtime} onChange={(event) => setRuntime(event.target.value)}>
            <option value="">All</option>
            {profiles.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
            {runtime && !profiles.includes(runtime) ? <option value={runtime}>{runtime}</option> : null}
          </select>
        </label>
        <label>
          Created after
          <input aria-label="Created after" type="date" value={createdAfter} onChange={(event) => setCreatedAfter(event.target.value)} />
        </label>
        <label>
          Created before
          <input aria-label="Created before" type="date" value={createdBefore} onChange={(event) => setCreatedBefore(event.target.value)} />
        </label>
        <label>
          Last activity after
          <input aria-label="Last activity after" type="date" value={updatedAfter} onChange={(event) => setUpdatedAfter(event.target.value)} />
        </label>
        <label>
          Sort
          <select aria-label="Sort" value={sort} onChange={(event) => setSort(event.target.value as ExecutionListFilters['sort'])}>
            <option value="recent">Most recently active</option>
            <option value="oldest_active">Oldest active</option>
            <option value="progress">Progress</option>
            <option value="created">Creation time</option>
          </select>
        </label>
        <label>
          <span>Attention</span>
          <input
            type="checkbox"
            checked={attentionOnly}
            onChange={(event) => setAttentionOnly(event.target.checked)}
          />
          Needs attention
        </label>
      </form>

      {query.isLoading ? <p>Loading executions…</p> : null}
      {query.isError ? (
        <p className={styles.error} role="alert">
          {query.error instanceof Error ? query.error.message : 'Could not load executions.'}
          <button type="button" onClick={() => void query.refetch()}>
            Retry
          </button>
        </p>
      ) : null}
      {query.data && query.data.items.length === 0 ? (
        <p>No executions are stored for this filter.</p>
      ) : null}

      <div className={styles.list}>
        {query.data?.items.map((item) => (
          <Link
            key={item.id}
            to={`/executions/${encodeURIComponent(item.id)}`}
            className={item.attention_required ? `${styles.row} ${styles.rowAttention}` : styles.row}
          >
            <div>
              <h2>{item.name}</h2>
              <p className={styles.meta}>{item.id}</p>
              <p>{item.goal}</p>
              <p className={styles.meta}>
                Runtime {item.runtime} · Started {item.created_at} · Last activity {item.updated_at}
              </p>
              <p className={styles.meta}>
                Active objective{' '}
                {item.active_objective
                  ? `${item.active_objective} (${item.active_objective_source})`
                  : 'Unavailable'}
              </p>
              {item.attention_required ? (
                <p className={styles.attention}>Needs attention. {item.attention_reasons.join('; ')}</p>
              ) : (
                <p className={styles.meta}>No attention flag</p>
              )}
            </div>
            <ExecutionStatus status={item.status} />
            <ExecutionProgress
              reported={item.reported_progress}
              verified={item.verified_progress}
              estimated={item.estimated_progress}
              available={item.progress_available}
              passed={item.passed_objectives}
              total={item.objective_count}
            />
          </Link>
        ))}
      </div>
    </div>
  )
}

function Count({ label, value }: { label: string; value: number }) {
  return (
    <div className={styles.count}>
      <strong>{value}</strong>
      <span>{label}</span>
    </div>
  )
}
