import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import ReactMarkdown from 'react-markdown'
import { Accordion, AccordionDetails, AccordionSummary, Alert, Box, Button, Card, CardContent, Chip, CircularProgress, Grid, List, ListItem, ListItemText, MenuItem, TextField, Typography } from '@mui/material'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import DataTable from '../../components/DataTable'
import RecordCollaboration from '../../components/RecordCollaboration'
import { errorMessage, getList, getOne, post } from '../../api/client'
import { PriorityBadge, StatusChip } from '../../components/StatusChip'

export function MyRequestsPage() {
  return (
    <Box sx={{ display: 'grid', gap: 3 }}>
      <Typography variant="h4">My requests and tickets</Typography>
      <DataTable
        title="Service requests"
        endpoint="/requests"
        rowPath={(row: any) => `/portal/requests/${row.id}`}
        columns={[
          { key: 'number', label: 'Number' },
          { key: 'subject', label: 'Subject' },
          { key: 'state', label: 'Stage', render: (r: any) => <StatusChip value={r.state} /> },
          { key: 'created_at', label: 'Created', render: (r: any) => new Date(r.created_at).toLocaleString() }
        ]}
      />
      <DataTable
        title="Requested items"
        endpoint="/requested-items"
        rowPath={(row: any) => `/portal/requests/${row.request_id}`}
        columns={[
          { key: 'number', label: 'Item' },
          { key: 'subject', label: 'Subject' },
          { key: 'state', label: 'State', render: (r: any) => <StatusChip value={r.state} /> },
          { key: 'created_at', label: 'Created', render: (r: any) => new Date(r.created_at).toLocaleString() }
        ]}
      />
      <DataTable
        title="Incidents"
        endpoint="/incidents"
        rowPath={(row: any) => `/portal/incidents/${row.id}`}
        columns={[
          { key: 'number', label: 'Number' },
          { key: 'subject', label: 'Subject' },
          { key: 'state', label: 'State', render: (r: any) => <StatusChip value={r.state} /> },
          { key: 'priority', label: 'Priority', render: (r: any) => <PriorityBadge value={r.priority} /> },
          { key: 'created_at', label: 'Created', render: (r: any) => new Date(r.created_at).toLocaleString() }
        ]}
      />
    </Box>
  )
}

export function PortalTicketDetailPage({ endpoint, title }: { endpoint: '/requests' | '/incidents'; title: string }) {
  const { id = '' } = useParams()
  const queryClient = useQueryClient()
  const [note, setNote] = useState('')
  const [message, setMessage] = useState('')
  const { data: ticket, isLoading, error } = useQuery({
    queryKey: ['portal-ticket', endpoint, id],
    queryFn: () => getOne(`${endpoint}/${id}`),
    enabled: !!id
  })
  const isClosed = ['resolved', 'closed', 'completed'].includes(ticket?.state)
  const [rating, setRating] = useState('5')
  const [surveyId, setSurveyId] = useState('')
  const { data: surveys } = useQuery({
    queryKey: ['active-surveys'],
    queryFn: () => getList('/surveys', { page_size: 20 }),
    enabled: isClosed
  })
  const submitSurvey = useMutation({
    mutationFn: () => post('/survey-responses', {
      survey_id: surveyId || surveys?.items?.[0]?.id,
      record_type: endpoint === '/requests' ? 'request' : 'incident',
      record_id: id,
      rating: Number(rating)
    }),
    onSuccess: () => setMessage('Thank you for your feedback'),
    onError: (err) => setMessage(errorMessage(err))
  })
  const addNote = useMutation({
    mutationFn: () => post(`${endpoint}/${id}/work-notes`, { note }),
    onSuccess: () => {
      setNote('')
      setMessage('Update added')
      queryClient.invalidateQueries({ queryKey: ['portal-ticket', endpoint, id] })
    },
    onError: (err) => setMessage(errorMessage(err))
  })

  if (isLoading) return <Box sx={{ display: 'grid', placeItems: 'center', p: 8 }}><CircularProgress /></Box>
  if (error || !ticket) return <Alert severity="error">This record could not be loaded.</Alert>
  const surveyOptions = surveys?.items || []
  const selectedSurvey = surveyOptions.find((survey: any) => survey.id === surveyId) || surveyOptions[0]

  return (
    <Box sx={{ display: 'grid', gap: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
        <Typography variant="h4">{ticket.number}</Typography>
        <StatusChip value={ticket.state} />
        {ticket.priority && <PriorityBadge value={ticket.priority} />}
        {(ticket.sla_instances || []).slice(0, 2).map((sla: any) => <Chip key={`${sla.target_type}-${sla.due_at}`} size="small" color={sla.state === 'breached' ? 'error' : sla.state === 'breaching' ? 'warning' : 'info'} label={`${sla.target_type} SLA ${sla.state.replace('_', ' ')}`} />)}
      </Box>
      {message && <Alert severity={message.includes('failed') ? 'error' : 'success'} onClose={() => setMessage('')}>{message}</Alert>}
      <Grid container spacing={2}>
        <Grid item xs={12} md={7}>
          <Card><CardContent sx={{ display: 'grid', gap: 2 }}>
            <Typography variant="h5">{ticket.subject}</Typography>
            <Typography color="text.secondary">{title} opened {new Date(ticket.created_at).toLocaleString()}</Typography>
            <Typography sx={{ whiteSpace: 'pre-wrap' }}>{ticket.description || 'No description provided.'}</Typography>
            {ticket.variables && Object.keys(ticket.variables).length > 0 && (
              <Box>
                <Typography variant="h6" gutterBottom>Request answers</Typography>
                <List dense>{Object.entries(ticket.variables).map(([key, value]) => <ListItem key={key}><ListItemText primary={key.replaceAll('_', ' ')} secondary={String(value)} /></ListItem>)}</List>
              </Box>
            )}
            {(ticket.items || []).length > 0 && (
              <Box>
                <Typography variant="h6" gutterBottom>Requested items</Typography>
                <List dense>{ticket.items.map((item: any) => <ListItem key={item.id}><ListItemText primary={`${item.number} — ${item.subject}`} secondary={<StatusChip value={item.state} />} /></ListItem>)}</List>
              </Box>
            )}
            {ticket.resolution_notes && <Alert severity="success">Resolution: {ticket.resolution_notes}</Alert>}
          </CardContent></Card>
        </Grid>
        <Grid item xs={12} md={5}>
          <Card><CardContent>
            <Typography variant="h6">Updates</Typography>
            <Box sx={{ display: 'flex', gap: 1, my: 2 }}>
              <TextField size="small" fullWidth label="Add an update" value={note} onChange={(e) => setNote(e.target.value)} />
              <Button variant="contained" disabled={!note.trim() || addNote.isPending} onClick={() => addNote.mutate()}>Add</Button>
            </Box>
            <List dense>
              {(ticket.work_notes || []).slice().reverse().map((item: any, index: number) => <ListItem key={index}><ListItemText primary={item.note} secondary={new Date(item.created_at).toLocaleString()} /></ListItem>)}
              {(ticket.work_notes || []).length === 0 && <Typography color="text.secondary">No updates yet.</Typography>}
            </List>
          </CardContent></Card>
          <RecordCollaboration recordType={endpoint === '/requests' ? 'request' : 'incident'} recordId={id} portal />
          {isClosed && selectedSurvey && (
            <Card><CardContent sx={{ display: 'grid', gap: 2 }}>
              <Typography variant="h6">How was your experience?</Typography>
              <TextField select size="small" label="Survey" value={selectedSurvey?.id || ''} onChange={(e) => setSurveyId(e.target.value)}>
                {surveyOptions.map((survey: any) => <MenuItem key={survey.id} value={survey.id}>{survey.name}</MenuItem>)}
              </TextField>
              <TextField select size="small" label="Rating" value={rating} onChange={(e) => setRating(e.target.value)}>
                {Array.from({ length: (selectedSurvey?.scale_max || 5) - (selectedSurvey?.scale_min || 1) + 1 }, (_, index) => (selectedSurvey?.scale_min || 1) + index).map((value) => <MenuItem key={value} value={String(value)}>{value}</MenuItem>)}
              </TextField>
              <Button variant="contained" disabled={submitSurvey.isPending} onClick={() => submitSurvey.mutate()}>Submit feedback</Button>
            </CardContent></Card>
          )}
        </Grid>
      </Grid>
    </Box>
  )
}

export function PortalKnowledgePage() {
  const [input, setInput] = useState('')
  const [q, setQ] = useState('')
  const { data } = useQuery({ queryKey: ['portal-kb', q], queryFn: () => q ? getList('/kb/search', { q, page_size: 20 }) : getList('/kb', { page_size: 20 }) })
  return (
    <Box sx={{ display: 'grid', gap: 2 }}>
      <Typography variant="h4">Knowledge base</Typography>
      <TextField placeholder="Search articles" value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') setQ(input) }} />
      {(data?.items || []).map((article: any) => (
        <Accordion key={article.id}>
          <AccordionSummary expandIcon={<ExpandMoreIcon />}><Typography>{article.title}</Typography></AccordionSummary>
          <AccordionDetails><ReactMarkdown>{article.body}</ReactMarkdown></AccordionDetails>
        </Accordion>
      ))}
      {(data?.items || []).length === 0 && <Card><CardContent><Typography color="text.secondary">No articles found.</Typography></CardContent></Card>}
    </Box>
  )
}
