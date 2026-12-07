import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import ExecutionDetailPage from './ExecutionDetailPage'

const detail = {
  ok: true,
  execution: {
    summary: {
      id: 'EX-1',
      name: 'Nightshift modernization',
      goal: 'Migrate the service',
      status: 'running',
      profile: 'nightshift',
      runtime: 'nightshift',
      runtime_source: 'profile',
      repository: 'metagit-cli',
      workdir: '/work',
      objective_count: 2,
      passed_objectives: 1,
      reported_progress: null,
      verified_progress: 0.5,
      estimated_progress: 0.75,
      progress_available: true,
      active_objective_id: 'obj-002',
      active_objective: 'Port business logic',
      active_objective_source: 'derived',
      active_objective_note: 'Derived from the earliest running objective.',
      attention_required: false,
      attention_reasons: [],
      created_at: '2026-12-07T10:00:00Z',
      updated_at: '2026-12-07T10:30:00Z',
    },
    original_goal: 'Migrate the service',
    plan_revision: 0,
    schema_version: '1.0.0',
    objectives: [
      {
        objective_id: 'obj-001',
        title: 'Analyze',
        outcome: 'Map the service',
        status: 'passed',
        weight: 1,
        depends_on: [],
        child_ids: ['obj-002'],
        acceptance: ['notes exist'],
        reported_progress: null,
        verified_complete: true,
        created_at: '2026-12-07T10:00:00Z',
        updated_at: '2026-12-07T10:10:00Z',
        started_at: '2026-12-07T10:01:00Z',
        completed_at: '2026-12-07T10:10:00Z',
        evidence_available: false,
        git_available: false,
      },
      {
        objective_id: 'obj-002',
        title: 'Port business logic',
        outcome: 'Behavior matches',
        status: 'running',
        weight: 1,
        depends_on: ['obj-001'],
        child_ids: [],
        acceptance: ['parity report exists'],
        reported_progress: null,
        verified_complete: false,
        created_at: '2026-12-07T10:11:00Z',
        updated_at: '2026-12-07T10:20:00Z',
        started_at: '2026-12-07T10:12:00Z',
        completed_at: null,
        evidence_available: false,
        git_available: false,
      },
    ],
    objective_roots: ['obj-001'],
    dependency_cycle: false,
    progress_policy: {
      verified: 'Only passed objectives count.',
      estimated: 'Running objectives count at half weight.',
      reported: 'reported_progress is not stored.',
    },
    started_at: '2026-12-07T10:05:00Z',
    git: { available: false, reason: 'No git associations are stored.' },
    decisions: [],
    decisions_note: 'Rows come from durable events.',
    evidence: { available: false, reason: 'No evidence collection.', items: [] },
    resources: {
      elapsed_seconds: 1800,
      elapsed_available: true,
      note: 'Other resources are not stored.',
      agent_sessions: null,
      model_usage: null,
      token_consumption: null,
      estimated_cost: null,
      tool_invocations: null,
      retry_count: null,
      concurrent_workers: null,
    },
  },
}

const events = {
  ok: true,
  items: [
    {
      sequence: 1,
      event_id: 'evt-2',
      execution_id: 'EX-1',
      event: 'objective.state.changed',
      timestamp: '2026-12-07T10:12:00Z',
      actor: 'test',
      objective_id: 'obj-002',
      from_state: 'ready',
      to_state: 'running',
      payload: { validation_satisfied: false },
      causation_id: null,
    },
    {
      sequence: 0,
      event_id: 'evt-1',
      execution_id: 'EX-1',
      event: 'execution.created',
      timestamp: '2026-12-07T10:00:00Z',
      actor: 'test',
      objective_id: null,
      from_state: null,
      to_state: 'draft',
      payload: { name: 'Nightshift modernization' },
      causation_id: null,
    },
  ],
  next_cursor: null,
  order: 'desc',
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/executions/EX-1']}>
        <Routes>
          <Route path="/executions/:executionId" element={<ExecutionDetailPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('ExecutionDetailPage', () => {
  beforeEach(() => {
    let status = 'running'
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo, init?: RequestInit) => {
        const url = String(input)
        if (init?.method === 'POST' && url.endsWith('/pause')) {
          status = 'paused'
          return json(detailWithStatus(status))
        }
        if (url.includes('/events')) return json(events)
        if (url.includes('/v3/executions/EX-1')) return json(detailWithStatus(status))
        return json({}, 404)
      }),
    )
  })

  it('renders the objective hierarchy, progress, and an expandable event', async () => {
    renderPage()
    expect(await screen.findByRole('heading', { name: 'Nightshift modernization' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Analyze' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Port business logic' })).toBeInTheDocument()
    expect(screen.getByText('Depends on obj-001')).toBeInTheDocument()
    expect(screen.getByText('reported_progress is not stored.')).toBeInTheDocument()
    expect(screen.getByText(/No git associations are stored/)).toBeInTheDocument()
    expect(screen.getByText('Token consumption')).toBeInTheDocument()
    expect(screen.getAllByText('Unavailable').length).toBeGreaterThan(0)
    const created = await screen.findByText('execution.created', { selector: 'strong' })
    const changed = screen.getByText('objective.state.changed', { selector: 'strong' })
    expect(created.compareDocumentPosition(changed) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    fireEvent.click(screen.getAllByRole('button', { name: 'Show payload' })[0])
    expect(screen.getByText(/"name": "Nightshift modernization"/)).toBeInTheDocument()
  })

  it('confirms pause and shows the resulting status', async () => {
    renderPage()
    await screen.findByRole('heading', { name: 'Nightshift modernization' })
    fireEvent.click(screen.getByRole('button', { name: 'Pause' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm pause' }))
    expect(await screen.findByText('Paused')).toBeInTheDocument()
  })
})

function detailWithStatus(status: string) {
  return {
    ...detail,
    execution: { ...detail.execution, summary: { ...detail.execution.summary, status } },
  }
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}
