import type { ReactNode } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import ModuleList from '../../pages/ModuleList'
import { incidentConfig } from '../../features/moduleConfig'

vi.mock('../../api/client', () => ({
  getList: vi.fn().mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 }),
  post: vi.fn().mockResolvedValue({ id: 'new-ticket' }),
  errorMessage: (x: any) => x?.message || 'error'
}))

function wrapper(children: ReactNode) {
  return <QueryClientProvider client={new QueryClient()}><MemoryRouter>{children}</MemoryRouter></QueryClientProvider>
}

test('incident create form exposes triage fields', async () => {
  render(wrapper(<ModuleList config={incidentConfig} />))
  fireEvent.click(screen.getByText('New incident'))
  expect(await screen.findByText('Subject')).toBeInTheDocument()
  expect(screen.getAllByText('Description')[0]).toBeInTheDocument()
  expect(screen.getAllByText('Impact')[0]).toBeInTheDocument()
  expect(screen.getAllByText('Urgency')[0]).toBeInTheDocument()
})
