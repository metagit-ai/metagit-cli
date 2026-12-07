import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import ExecutionsPage from './ExecutionsPage'

const list = {
  ok: true,
  items: [
    {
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
      estimated_progress: 0.5,
      progress_available: true,
      active_objective_id: 'obj-002',
      active_objective: 'Port business logic',
      active_objective_source: 'derived',
      active_objective_note: null,
      attention_required: false,
      attention_reasons: [],
      created_at: '2026-12-07T10:00:00Z',
      updated_at: '2026-12-07T10:30:00Z',
    },
    {
      id: 'EX-2',
      name: 'Blocked migration',
      goal: 'Wait for the environment',
      status: 'blocked',
      profile: 'nightshift',
      runtime: 'nightshift',
      runtime_source: 'profile',
      repository: 'metagit-cli',
      workdir: '/work',
      objective_count: 1,
      passed_objectives: 0,
      reported_progress: null,
      verified_progress: 0,
      estimated_progress: 0,
      progress_available: true,
      active_objective_id: null,
      active_objective: null,
      active_objective_source: 'unavailable',
      active_objective_note: null,
      attention_required: true,
      attention_reasons: ['execution state is blocked'],
      created_at: '2026-12-07T09:00:00Z',
      updated_at: '2026-12-07T09:10:00Z',
    },
  ],
  next_cursor: null,
  counts: {
    total: 2,
    active: 1,
    paused: 0,
    blocked: 1,
    completed: 0,
    failed: 0,
    cancelled: 0,
    attention_required: 1,
    by_status: { running: 1, blocked: 1 },
    profiles: ['nightshift'],
  },
  attention_rule: 'attention is stored state',
  progress_policy: { verified: 'verified', estimated: 'estimated', reported: 'reported is null' },
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ExecutionsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('ExecutionsPage', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo) => {
        const url = String(input)
        if (url.includes('status=blocked')) {
          return json({ ...list, items: list.items.filter((item) => item.status === 'blocked') })
        }
        if (url.includes('/v3/executions')) return json(list)
        return json({}, 404)
      }),
    )
  })

  it('renders stored executions and filters by status', async () => {
    renderPage()
    expect(await screen.findByRole('heading', { name: 'Nightshift modernization' })).toBeInTheDocument()
    expect(screen.getAllByText('Needs attention').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Reported').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Unavailable').length).toBeGreaterThan(0)
    fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'blocked' } })
    expect(await screen.findByRole('heading', { name: 'Blocked migration' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Nightshift modernization' })).not.toBeInTheDocument()
  })

  it('shows an empty collection', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        json({
          ...list,
          items: [],
          counts: { ...list.counts, total: 0, active: 0, blocked: 0, attention_required: 0, by_status: {} },
        }),
      ),
    )
    renderPage()
    expect(await screen.findByText('No executions are stored for this filter.')).toBeInTheDocument()
  })

  it('shows an error state', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ error: { message: 'store unavailable' } }, 500)))
    renderPage()
    expect(await screen.findByRole('alert')).toHaveTextContent('store unavailable')
  })
})

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}
