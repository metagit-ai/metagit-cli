import { formatElapsed } from '../../lib/executionEvents'
import type { ResourceSection } from '../../types/execution'
import styles from './executions.module.css'

const UNAVAILABLE = [
  ['Agent sessions', 'agent_sessions'],
  ['Model usage', 'model_usage'],
  ['Token consumption', 'token_consumption'],
  ['Estimated cost', 'estimated_cost'],
  ['Tool invocations', 'tool_invocations'],
  ['Retry count', 'retry_count'],
  ['Concurrent workers', 'concurrent_workers'],
] as const

export default function ExecutionResources({ resources }: { resources: ResourceSection }) {
  return (
    <section className={styles.section}>
      <h2>Resource utilization</h2>
      <p className={styles.meta}>{resources.note}</p>
      <dl className={styles.facts}>
        <div>
          <dt>Elapsed</dt>
          <dd>{formatElapsed(resources.elapsed_seconds, resources.elapsed_available)}</dd>
        </div>
        {UNAVAILABLE.map(([label, key]) => (
          <div key={key}>
            <dt>{label}</dt>
            <dd>{resources[key] === null || resources[key] === undefined ? 'Unavailable' : String(resources[key])}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
