import ExecutionStatus from './ExecutionStatus'
import styles from './executions.module.css'
import type { ObjectiveView } from '../../types/execution'

interface ObjectiveTreeProps {
  objectives: ObjectiveView[]
  roots: string[]
  dependencyCycle: boolean
}

export default function ObjectiveTree({ objectives, roots, dependencyCycle }: ObjectiveTreeProps) {
  const byId = new Map(objectives.map((item) => [item.objective_id, item]))
  if (objectives.length === 0) {
    return <p className={styles.meta}>No objectives are stored for this execution.</p>
  }
  return (
    <div>
      {dependencyCycle ? (
        <p className={styles.note}>
          A dependency cycle is stored. The tree omits edges that return to an ancestor. Dependencies are still listed on each objective.
        </p>
      ) : null}
      <ul className={styles.tree}>
        {roots.map((rootId) => {
          const objective = byId.get(rootId)
          if (!objective) return null
          return <ObjectiveNode key={rootId} objective={objective} byId={byId} trail={[]} />
        })}
      </ul>
    </div>
  )
}

function ObjectiveNode({
  objective,
  byId,
  trail,
}: {
  objective: ObjectiveView
  byId: Map<string, ObjectiveView>
  trail: string[]
}) {
  const nextTrail = [...trail, objective.objective_id]
  return (
    <li>
      <article className={styles.objective} aria-labelledby={`objective-${objective.objective_id}`}>
        <header className={styles.objectiveHeader}>
          <h3 id={`objective-${objective.objective_id}`}>{objective.title}</h3>
          <ExecutionStatus status={objective.status} />
        </header>
        <p>{objective.outcome}</p>
        <p className={styles.meta}>
          {objective.objective_id} · weight {objective.weight} · verified {objective.verified_complete ? 'yes' : 'no'} · reported progress unavailable
        </p>
        {objective.depends_on.length > 0 ? (
          <p className={styles.meta}>Depends on {objective.depends_on.join(', ')}</p>
        ) : null}
        {objective.acceptance.length > 0 ? (
          <ul className={styles.acceptance}>
            {objective.acceptance.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        ) : (
          <p className={styles.meta}>No acceptance criteria are stored.</p>
        )}
        <p className={styles.meta}>
          Started {objective.started_at ?? 'Unavailable'} · Completed {objective.completed_at ?? 'Unavailable'}
        </p>
        <p className={styles.meta}>
          Evidence {objective.evidence_available ? 'stored' : 'unavailable'} · Git association{' '}
          {objective.git_available ? 'stored' : 'unavailable'}
        </p>
      </article>
      {objective.child_ids.length > 0 ? (
        <ul className={styles.tree}>
          {objective.child_ids.map((childId) => {
            const child = byId.get(childId)
            if (!child || nextTrail.includes(childId)) return null
            return <ObjectiveNode key={childId} objective={child} byId={byId} trail={nextTrail} />
          })}
        </ul>
      ) : null}
    </li>
  )
}
