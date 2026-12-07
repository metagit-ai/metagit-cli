import type { EvidenceSection } from '../../types/execution'
import styles from './executions.module.css'

export default function ExecutionEvidence({ evidence }: { evidence: EvidenceSection }) {
  return (
    <section className={styles.section}>
      <h2>Validation and evidence</h2>
      {evidence.available ? null : <p className={styles.unavailable}>Unavailable. {evidence.reason}</p>}
      {evidence.items.length === 0 ? <p className={styles.meta}>No evidence items are stored.</p> : null}
      <ul>
        {evidence.items.map((item, index) => (
          <li key={`${item.type ?? 'evidence'}-${index}`}>{JSON.stringify(item)}</li>
        ))}
      </ul>
    </section>
  )
}
