import type { ReactNode } from 'react'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import DataTable from '../DataTable'

vi.mock('../../api/client', () => ({
  getList: vi.fn().mockResolvedValue({
    items: [{ id: '1', number: 'INC1001', subject: 'VPN is down', state: 'new', created_at: '2026-01-01T00:00:00Z' }],
    total: 1,
    page: 1,
    page_size: 10
  })
}))

function wrapper(children: ReactNode) {
  return <QueryClientProvider client={new QueryClient()}><MemoryRouter>{children}</MemoryRouter></QueryClientProvider>
}

test('DataTable renders server-side rows', async () => {
  render(wrapper(<DataTable title="Incidents" endpoint="/incidents" columns={[{ key: 'number', label: 'Number' }, { key: 'subject', label: 'Subject' }]} />))
  expect(screen.getByText('Incidents')).toBeInTheDocument()
  expect(await screen.findByText('VPN is down')).toBeInTheDocument()
  expect(screen.getByText('INC1001')).toBeInTheDocument()
})
