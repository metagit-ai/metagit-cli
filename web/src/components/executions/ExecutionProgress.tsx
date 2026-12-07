import { formatRatio } from '../../lib/executionEvents'
import type { ProgressPolicy } from '../../types/execution'
import styles from './executions.module.css'

interface ExecutionProgressProps {
  reported: number | null
  verified: number | null
  estimated: number | null
  available: boolean
  policy?: ProgressPolicy
  passed?: number
  total?: number
}

export default function ExecutionProgress({
  reported,
  verified,
  estimated,
  available,
  policy,
  passed,
  total,
}: ExecutionProgressProps) {
  return (
    <div className={styles.progress}>
      <ProgressItem label="Reported" value={formatRatio(reported, reported !== null)} detail={policy?.reported} />
      <ProgressItem
        label="Verified"
        value={formatRatio(verified, available)}
        detail={policy?.verified}
      />
      <ProgressItem
        label="Estimated"
        value={formatRatio(estimated, available)}
        detail={policy?.estimated}
      />
      {typeof passed === 'number' && typeof total === 'number' ? (
        <p className={styles.meta}>
          Passed objectives {passed} of {total}
        </p>
      ) : null}
    </div>
  )
}

function ProgressItem({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <p className={styles.progressItem}>
      <span className={styles.progressLabel}>{label}</span>
      <strong>{value}</strong>
      {detail ? <span className={styles.meta}>{detail}</span> : null}
    </p>
  )
}
