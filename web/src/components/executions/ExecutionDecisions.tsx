import ExecutionStatus from './ExecutionStatus'
import styles from './executions.module.css'
import type { DecisionRecord } from '../../types/execution'

interface ExecutionDecisionsProps {
  decisions: DecisionRecord[]
  note: string
}

export default function ExecutionDecisions({ decisions, note }: ExecutionDecisionsProps) {
  return (
    <section className={styles.section}>
      <h2>Decisions and blockers</h2>
      <p className={styles.meta}>{note}</p>
      {decisions.length === 0 ? <p>No durable decisions or blockers are stored.</p> : null}
      <ul className={styles.decisionList}>
        {decisions.map((item) => (
          <li key={item.event_id} className={styles.decision}>
            <div className={styles.eventHeader}>
              <time dateTime={item.timestamp}>{item.timestamp}</time>
              <span>{item.kind}</span>
              {item.status ? <ExecutionStatus status={item.status} /> : null}
              {item.attention_required ? <span className={styles.attention}>Needs attention</span> : null}
            </div>
            <p>{item.description}</p>
            <p className={styles.meta}>
              Event {item.event_id}
              {item.objective_id ? ` · objective ${item.objective_id}` : ''} · source {item.source}
            </p>
          </li>
        ))}
      </ul>
    </section>
  )
}
