import type {
  EventFilters,
  EventPageResponse,
  EvidenceResponse,
  ExecutionDetailResponse,
  ExecutionListFilters,
  ExecutionListResponse,
} from '../types/execution'

export class ExecutionApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ExecutionApiError'
    this.status = status
  }
}

function queryString(params: object): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === '') continue
    search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...init?.headers,
    },
  })
  const text = await response.text()
  let data: unknown = null
  if (text) {
    try {
      data = JSON.parse(text) as unknown
    } catch {
      data = text
    }
  }
  if (!response.ok) {
    const message = readError(data) ?? response.statusText
    throw new ExecutionApiError(response.status, message)
  }
  return data as T
}

function readError(data: unknown): string | null {
  if (typeof data !== 'object' || data === null || !('error' in data)) return null
  const error = (data as { error?: { message?: unknown } }).error
  return typeof error?.message === 'string' ? error.message : null
}

export function fetchExecutions(filters: ExecutionListFilters = {}): Promise<ExecutionListResponse> {
  return requestJson(`/v3/executions${queryString(filters)}`)
}

export function fetchExecution(executionId: string): Promise<ExecutionDetailResponse> {
  return requestJson(`/v3/executions/${encodeURIComponent(executionId)}`)
}

export function fetchExecutionEvents(
  executionId: string,
  filters: EventFilters = {},
): Promise<EventPageResponse> {
  return requestJson(`/v3/executions/${encodeURIComponent(executionId)}/events${queryString(filters)}`)
}

export function fetchExecutionEvidence(executionId: string): Promise<EvidenceResponse> {
  return requestJson(`/v3/executions/${encodeURIComponent(executionId)}/evidence`)
}

export function pauseExecution(executionId: string): Promise<ExecutionDetailResponse> {
  return requestJson(`/v3/executions/${encodeURIComponent(executionId)}/pause`, { method: 'POST' })
}

export function resumeExecution(executionId: string): Promise<ExecutionDetailResponse> {
  return requestJson(`/v3/executions/${encodeURIComponent(executionId)}/resume`, { method: 'POST' })
}

export function executionStreamUrl(executionId: string, cursor: string | null): string {
  const base = `/v3/executions/${encodeURIComponent(executionId)}/stream`
  return cursor ? `${base}?cursor=${encodeURIComponent(cursor)}` : base
}
