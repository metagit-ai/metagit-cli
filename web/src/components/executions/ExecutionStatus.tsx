import { statusLabel } from '../../lib/executionEvents'
import styles from './executions.module.css'

interface ExecutionStatusProps {
  status: string
}

export default function ExecutionStatus({ status }: ExecutionStatusProps) {
  return (
    <span className={styles.status} data-status={status}>
      <span className={styles.statusMark} aria-hidden>
        {statusMark(status)}
      </span>
      {statusLabel(status)}
    </span>
  )
}

function statusMark(status: string): string {
  if (status === 'blocked' || status === 'awaiting_approval' || status === 'handoff_pending') return '!'
  if (status === 'failed') return '×'
  if (status === 'completed' || status === 'passed') return '✓'
  if (status === 'paused') return '❚❚'
  if (status === 'running' || status === 'validating' || status === 'finalizing') return '●'
  return '○'
}
