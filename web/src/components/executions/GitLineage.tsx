import type { UnavailableSection } from '../../types/execution'
import styles from './executions.module.css'

export default function GitLineage({ git }: { git: UnavailableSection }) {
  if (!git.available) {
    return (
      <section className={styles.section}>
        <h2>Git lineage</h2>
        <p className={styles.unavailable}>Unavailable. {git.reason}</p>
      </section>
    )
  }
  return (
    <section className={styles.section}>
      <h2>Git lineage</h2>
      <p>Stored Git associations would appear here.</p>
    </section>
  )
}
