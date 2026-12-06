import { useQuery } from '@tanstack/react-query'
import { Alert, Box, Card, CardContent, Chip, Grid, LinearProgress, List, ListItemButton, ListItemText, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { getOne } from '../../api/client'

function MetricCard({ title, value, color = 'primary' }: { title: string; value: number | string; color?: string }) {
  return (
    <Card><CardContent>
      <Typography color="text.secondary" variant="body2">{title}</Typography>
      <Typography variant="h4" color={color} sx={{ fontWeight: 750 }}>{value}</Typography>
    </CardContent></Card>
  )
}

export default function DashboardPage() {
  const navigate = useNavigate()
  const { data, isLoading, error } = useQuery({ queryKey: ['metrics-overview'], queryFn: () => getOne('/metrics/overview'), refetchInterval: 30000 })
  if (isLoading) return <LinearProgress />
  if (error) return <Alert severity="error">Could not load dashboard metrics.</Alert>
  const priorities = data?.open_by_priority || {}
  const maxPriority = Math.max(1, ...Object.values(priorities).map((x) => Number(x)))
  return (
    <Box sx={{ display: 'grid', gap: 3 }}>
      <Typography variant="h5">Service desk dashboard</Typography>
      <Grid container spacing={2}>
        <Grid item xs={12} md={3}><MetricCard title="Open incidents" value={data.open_incidents} /></Grid>
        <Grid item xs={12} md={3}><MetricCard title="SLA breaches" value={data.sla_breaches} color="error.main" /></Grid>
        <Grid item xs={12} md={3}><MetricCard title="Open requests" value={data.open_requests} /></Grid>
        <Grid item xs={12} md={3}><MetricCard title="Requested items" value={data.open_requested_items || 0} /></Grid>
        <Grid item xs={12} md={3}><MetricCard title="Open changes" value={data.open_changes} /></Grid>
        <Grid item xs={12} md={3}><MetricCard title="Open tasks" value={data.open_tasks || 0} /></Grid>
        <Grid item xs={12} md={3}><MetricCard title="Pending approvals" value={data.pending_approvals || 0} color="warning.main" /></Grid>
        <Grid item xs={12} md={3}><MetricCard title="Active outages" value={data.active_outages || 0} color="error.main" /></Grid>
      </Grid>
      <Grid container spacing={2}>
        <Grid item xs={12} md={3}>
          <Card><CardContent>
            <Typography variant="h6" gutterBottom>Open by priority</Typography>
            {['1', '2', '3', '4'].map((priority) => {
              const count = priorities[priority] || 0
              return <Box key={priority} sx={{ display: 'flex', alignItems: 'center', gap: 1, my: 1 }}>
                <Chip label={`P${priority}`} size="small" color={priority === '1' ? 'error' : priority === '2' ? 'warning' : 'info'} />
                <Box sx={{ flex: 1, height: 10, bgcolor: '#edf2f7', borderRadius: 5 }}><Box sx={{ width: `${(count / maxPriority) * 100}%`, height: 10, bgcolor: 'primary.main', borderRadius: 5 }} /></Box>
                <Typography width={30}>{count}</Typography>
              </Box>
            })}
          </CardContent></Card>
        </Grid>
        <Grid item xs={12} md={3}>
          <Card><CardContent>
            <Typography variant="h6" gutterBottom>Incident categories</Typography>
            <List dense>
              {Object.entries(data.incident_by_category || {}).slice(0, 6).map(([category, count]) => <ListItemButton key={category} onClick={() => navigate(`/incidents?category=${encodeURIComponent(category)}`)}><ListItemText primary={category} secondary={`${count} open`} /></ListItemButton>)}
              {Object.keys(data.incident_by_category || {}).length === 0 && <Typography color="text.secondary">No categorized incidents.</Typography>}
            </List>
          </CardContent></Card>
        </Grid>
        <Grid item xs={12} md={3}>
          <Card><CardContent>
            <Typography variant="h6" gutterBottom>Breaching soon / breached</Typography>
            <List dense>
              {(data.breaching_soon || []).map((item: any) => <ListItemButton key={item.id} onClick={() => navigate(`/${item.type === 'incident' ? 'incidents' : item.type === 'request' ? 'requests' : 'changes'}/${item.id}`)}><ListItemText primary={`${item.number || ''} ${item.subject}`} secondary={`Due ${new Date(item.due_at).toLocaleString()}`} /></ListItemButton>)}
              {(data.breaching_soon || []).length === 0 && <Typography color="text.secondary">No active SLA risk.</Typography>}
            </List>
          </CardContent></Card>
        </Grid>
        <Grid item xs={12} md={3}>
          <Card><CardContent>
            <Typography variant="h6" gutterBottom>Oldest open incidents</Typography>
            <List dense>
              {(data.aging_incidents || []).map((item: any) => <ListItemButton key={item.id} onClick={() => navigate(`/incidents/${item.id}`)}><ListItemText primary={`${item.number} ${item.subject}`} secondary={new Date(item.created_at).toLocaleString()} /></ListItemButton>)}
            </List>
          </CardContent></Card>
        </Grid>
      </Grid>
    </Box>
  )
}
