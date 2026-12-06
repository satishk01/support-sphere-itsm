import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Box, Button, Card, CardContent, Grid, List, ListItem, ListItemText, MenuItem, TextField, Typography } from '@mui/material'
import DataTable from '../../components/DataTable'
import { errorMessage, getOne, patch, post } from '../../api/client'
import { PriorityBadge, StatusChip } from '../../components/StatusChip'

const taskStates = ['open', 'in_progress', 'blocked', 'completed', 'cancelled']
const approvalStates = ['requested', 'approved', 'rejected', 'cancelled']

export function TasksPage() {
  const queryClient = useQueryClient()
  const update = useMutation({
    mutationFn: ({ id, state }: { id: string; state: string }) => patch(`/tasks/${id}`, { state }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['table'] })
  })
  return (
    <DataTable
      title="Work tasks"
      endpoint="/tasks"
      columns={[
        { key: 'subject', label: 'Subject' },
        { key: 'parent_type', label: 'Parent' },
        { key: 'state', label: 'State', render: (r: any) => <StatusChip value={r.state} /> },
        { key: 'priority', label: 'Priority', render: (r: any) => r.priority ? <PriorityBadge value={r.priority} /> : '—' },
        { key: 'due_at', label: 'Due', render: (r: any) => r.due_at ? new Date(r.due_at).toLocaleString() : '—' }
      ]}
      filterFields={[{ key: 'state', label: 'State', options: taskStates }]}
      actions={(row: any) => (
        <TextField select size="small" value={row.state} disabled={update.isPending} onChange={(e) => update.mutate({ id: row.id, state: e.target.value })} sx={{ minWidth: 135 }}>
          {taskStates.map((state) => <MenuItem key={state} value={state}>{state.replaceAll('_', ' ')}</MenuItem>)}
        </TextField>
      )}
    />
  )
}

export function ApprovalsPage() {
  const queryClient = useQueryClient()
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: 'approved' | 'rejected' }) => post(`/approvals/${id}/decision`, { decision }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['table'] })
  })
  return (
    <DataTable
      title="Approval inbox"
      endpoint="/approvals"
      columns={[
        { key: 'record_type', label: 'Type' },
        { key: 'record_id', label: 'Record' },
        { key: 'stage', label: 'Stage' },
        { key: 'state', label: 'State', render: (r: any) => <StatusChip value={r.state} /> },
        { key: 'created_at', label: 'Requested', render: (r: any) => new Date(r.created_at).toLocaleString() }
      ]}
      filterFields={[{ key: 'state', label: 'State', options: approvalStates }]}
      quickFilters={[{ label: 'Pending', filters: { state: 'requested' } }]}
      actions={(row: any) => row.state === 'requested' && (
        <Box sx={{ display: 'flex', gap: 1 }}>
          <Button size="small" color="success" onClick={() => decide.mutate({ id: row.id, decision: 'approved' })}>Approve</Button>
          <Button size="small" color="warning" onClick={() => decide.mutate({ id: row.id, decision: 'rejected' })}>Reject</Button>
        </Box>
      )}
    />
  )
}

export function RequestedItemsPage() {
  return (
    <DataTable
      title="Requested items"
      endpoint="/requested-items"
      rowPath={(row: any) => `/requests/${row.request_id}`}
      columns={[
        { key: 'number', label: 'Number' },
        { key: 'subject', label: 'Subject' },
        { key: 'state', label: 'State', render: (r: any) => <StatusChip value={r.state} /> },
        { key: 'priority', label: 'Priority', render: (r: any) => r.priority ? <PriorityBadge value={r.priority} /> : '—' },
        { key: 'created_at', label: 'Created', render: (r: any) => new Date(r.created_at).toLocaleString() }
      ]}
      filterFields={[{ key: 'state', label: 'State', options: ['submitted', 'approval', 'fulfillment', 'completed', 'rejected', 'cancelled'] }]}
    />
  )
}

export function AlertsPage() {
  const queryClient = useQueryClient()
  const action = useMutation({
    mutationFn: ({ id, actionName }: { id: string; actionName: 'acknowledge' | 'close' }) => post(`/alerts/${id}/${actionName}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['table'] })
  })
  return (
    <DataTable
      title="Operations alerts"
      endpoint="/alerts"
      columns={[
        { key: 'title', label: 'Title' },
        { key: 'source', label: 'Source' },
        { key: 'severity', label: 'Severity', render: (r: any) => <StatusChip value={r.severity} /> },
        { key: 'state', label: 'State', render: (r: any) => <StatusChip value={r.state} /> },
        { key: 'created_at', label: 'Created', render: (r: any) => new Date(r.created_at).toLocaleString() }
      ]}
      filterFields={[
        { key: 'state', label: 'State', options: ['open', 'acknowledged', 'closed'] },
        { key: 'severity', label: 'Severity', options: ['critical', 'high', 'medium', 'low', 'info'] }
      ]}
      actions={(row: any) => (
        <Box sx={{ display: 'flex', gap: 1 }}>
          {row.state === 'open' && <Button size="small" onClick={() => action.mutate({ id: row.id, actionName: 'acknowledge' })}>Acknowledge</Button>}
          {row.state !== 'closed' && <Button size="small" color="warning" onClick={() => action.mutate({ id: row.id, actionName: 'close' })}>Close</Button>}
        </Box>
      )}
    />
  )
}

export function ChangeCalendarPage() {
  const { data, error } = useQuery({ queryKey: ['change-calendar'], queryFn: () => getOne('/changes/calendar') })
  if (error) return <Alert severity="error">{errorMessage(error)}</Alert>
  return (
    <Box sx={{ display: 'grid', gap: 2 }}>
      <Typography variant="h4">Change schedule</Typography>
      <Grid container spacing={2}>
        {[
          ['Planned changes', data?.changes || []],
          ['Maintenance windows', data?.maintenance_windows || []],
          ['Active outages', data?.outages || []]
        ].map(([title, items]) => (
          <Grid item xs={12} md={4} key={title as string}>
            <Card sx={{ height: '100%' }}><CardContent>
              <Typography variant="h6" gutterBottom>{title as string}</Typography>
              <List dense>
                {(items as any[]).map((item: any) => (
                  <ListItem key={item.id}>
                    <ListItemText
                      primary={`${item.number ? `${item.number} — ` : ''}${item.subject || item.name || item.title}`}
                      secondary={`${item.planned_start || item.started_at || item.starts_at ? new Date(item.planned_start || item.started_at || item.starts_at).toLocaleString() : 'Unscheduled'}${item.state ? ` • ${item.state}` : ''}`}
                    />
                  </ListItem>
                ))}
                {(items as any[]).length === 0 && <Typography color="text.secondary">No records.</Typography>}
              </List>
            </CardContent></Card>
          </Grid>
        ))}
      </Grid>
    </Box>
  )
}
