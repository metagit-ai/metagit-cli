export interface ProgressPolicy {
  verified: string
  estimated: string
  reported: string
}

export interface ExecutionSummary {
  id: string
  name: string
  goal: string
  status: string
  profile: string
  runtime: string
  runtime_source: 'profile'
  repository: string
  workdir: string
  objective_count: number
  passed_objectives: number
  reported_progress: number | null
  verified_progress: number | null
  estimated_progress: number | null
  progress_available: boolean
  active_objective_id: string | null
  active_objective: string | null
  active_objective_source: 'recorded' | 'derived' | 'unavailable'
  active_objective_note: string | null
  attention_required: boolean
  attention_reasons: string[]
  created_at: string
  updated_at: string
}

export interface ExecutionCounts {
  total: number
  active: number
  paused: number
  blocked: number
  completed: number
  failed: number
  cancelled: number
  attention_required: number
  by_status: Record<string, number>
  profiles: string[]
}

export interface ExecutionListResponse {
  ok: boolean
  items: ExecutionSummary[]
  next_cursor: string | null
  counts: ExecutionCounts
  attention_rule: string
  progress_policy: ProgressPolicy
}

export interface ObjectiveView {
  objective_id: string
  title: string
  outcome: string
  status: string
  weight: number
  depends_on: string[]
  child_ids: string[]
  acceptance: string[]
  reported_progress: number | null
  verified_complete: boolean
  created_at: string
  updated_at: string
  started_at: string | null
  completed_at: string | null
  evidence_available: boolean
  git_available: boolean
}

export interface DecisionRecord {
  kind: 'decision' | 'blocker' | 'failure'
  description: string
  timestamp: string
  objective_id: string | null
  status: string | null
  event_id: string
  attention_required: boolean
  source: 'durable_event'
}

export interface UnavailableSection {
  available: boolean
  reason: string
}

export interface EvidenceSection extends UnavailableSection {
  items: Array<Record<string, string>>
}

export interface ResourceSection {
  elapsed_seconds: number | null
  elapsed_available: boolean
  note: string
  agent_sessions: number | null
  model_usage: string | null
  token_consumption: number | null
  estimated_cost: number | null
  tool_invocations: number | null
  retry_count: number | null
  concurrent_workers: number | null
}

export interface ExecutionDetail {
  summary: ExecutionSummary
  original_goal: string
  plan_revision: number
  schema_version: string
  objectives: ObjectiveView[]
  objective_roots: string[]
  dependency_cycle: boolean
  progress_policy: ProgressPolicy
  started_at: string | null
  git: UnavailableSection
  decisions: DecisionRecord[]
  decisions_note: string
  evidence: EvidenceSection
  resources: ResourceSection
}

export interface ExecutionDetailResponse {
  ok: boolean
  execution: ExecutionDetail
}

export interface PublicEvent {
  sequence: number
  event_id: string
  execution_id: string
  event: string
  timestamp: string
  actor: string
  objective_id: string | null
  from_state: string | null
  to_state: string | null
  payload: Record<string, unknown>
  causation_id: string | null
}

export interface EventPageResponse {
  ok: boolean
  items: PublicEvent[]
  next_cursor: string | null
  order: 'asc' | 'desc'
}

export interface EvidenceResponse extends EvidenceSection {
  ok: boolean
  execution_id: string
}

export interface ExecutionListFilters {
  status?: string
  runtime?: string
  created_after?: string
  created_before?: string
  updated_after?: string
  attention_required?: boolean
  sort?: 'recent' | 'oldest_active' | 'progress' | 'created'
  limit?: number
  cursor?: string
}

export interface EventFilters {
  limit?: number
  cursor?: string
  order?: 'asc' | 'desc'
  event?: string
  objective_id?: string
  after?: string
  before?: string
}
