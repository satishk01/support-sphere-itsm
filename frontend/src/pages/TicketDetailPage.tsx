import { useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert, Box, Button, Card, CardContent, Chip, CircularProgress, Dialog, DialogActions,
  DialogContent, DialogTitle, Divider, Grid, List, ListItem, ListItemText, MenuItem,
  Step, StepLabel, Stepper, TextField, Typography
} from '@mui/material'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import { errorMessage, getList, getOne, patch, post } from '../api/client'
import type { Ticket } from '../api/types'
import { AIBadge, PriorityBadge, StatusChip } from '../components/StatusChip'
import RecordCollaboration from '../components/RecordCollaboration'
import { isManager } from '../store/auth'
import { useAuth } from '../store/auth'

type Props = {
  endpoint: string
  recordType: 'incident' | 'request' | 'problem' | 'change'
}

const changeSteps = ['draft', 'submitted', 'approved', 'implemented', 'closed']
const editableStates: Record<string, string[]> = {
  incident: ['new', 'triage', 'in_progress', 'on_hold'],
  problem: ['new', 'investigating', 'known_error', 'resolved', 'closed']
}

function slaLabel(ticket?: Ticket) {
  const active = (ticket?.sla_instances || []).filter((s) => !['met'].includes(s.state))
  if (!active.length) return null
  const next = active.sort((a, b) => a.due_at.localeCompare(b.due_at))[0]
  const seconds = Math.floor((new Date(next.due_at).getTime() - Date.now()) / 1000)
  const abs = Math.abs(seconds)
  const duration = `${Math.floor(abs / 3600)}h ${Math.floor((abs % 3600) / 60)}m`
  return { state: next.state, text: seconds < 0 ? `breached ${duration} ago` : `${duration} remaining`, type: next.target_type }
}

export default function TicketDetailPage({ endpoint, recordType }: Props) {
  const { id = '' } = useParams()
  const queryClient = useQueryClient()
  const { user } = useAuth()
  const [subject, setSubject] = useState<string | null>(null)
  const [description, setDescription] = useState<string | null>(null)
  const [note, setNote] = useState('')
  const [resolution, setResolution] = useState('')
  const [resolveOpen, setResolveOpen] = useState(false)
  const [assignee, setAssignee] = useState<string | null>(null)
  const [assignmentGroup, setAssignmentGroup] = useState<string | null>(null)
  const [selectedState, setSelectedState] = useState<string | null>(null)
  const [linkIncidentId, setLinkIncidentId] = useState('')
  const [message, setMessage] = useState('')
  const [aiOutput, setAiOutput] = useState<any>(null)

  const { data: ticket, isLoading, error } = useQuery<Ticket>({
    queryKey: [recordType, id],
    queryFn: () => getOne(`${endpoint}/${id}`),
    refetchInterval: 15000
  })
  const { data: audit } = useQuery({
    queryKey: ['audit', recordType, id],
    queryFn: () => getList('/audit', { record_type: recordType, record_id: id, page_size: 50 }),
    enabled: !!id
  })
  const { data: userOptions } = useQuery({
    queryKey: ['user-options'],
    queryFn: () => getList('/users', { page_size: 100, active: true })
  })
  const { data: groupOptions } = useQuery({
    queryKey: ['group-options'],
    queryFn: () => getList('/groups', { page_size: 100 })
  })
  const { data: incidentOptions } = useQuery({
    queryKey: ['incident-options'],
    queryFn: () => getList('/incidents', { page_size: 100, open: true }),
    enabled: recordType === 'problem' || recordType === 'incident'
  })
  const { data: conflicts } = useQuery({
    queryKey: ['change-conflicts', id],
    queryFn: () => getOne(`/changes/${id}/conflicts`),
    enabled: recordType === 'change' && !!id
  })

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: [recordType, id] })
    queryClient.invalidateQueries({ queryKey: ['audit', recordType, id] })
  }
  const action = useMutation({
    mutationFn: ({ actionName, body }: { actionName: string; body?: any }) => post(`${endpoint}/${id}/${actionName}`, body || {}),
    onSuccess: () => { invalidate(); setMessage('Action completed') },
    onError: (err) => setMessage(errorMessage(err))
  })
  const save = useMutation({
    mutationFn: (body: any) => patch(`${endpoint}/${id}`, body),
    onSuccess: () => { invalidate(); setMessage('Saved') },
    onError: (err) => setMessage(errorMessage(err))
  })
  const ai = useMutation({
    mutationFn: ({ path, body }: { path: string; body: any }) => post(`/ai/${path}`, body),
    onError: (err) => setMessage(errorMessage(err))
  })

  const sla = useMemo(() => slaLabel(ticket), [ticket])
  if (isLoading) return <Box sx={{ display: 'grid', placeItems: 'center', p: 8 }}><CircularProgress /></Box>
  if (error || !ticket) return <Alert severity="error">Record could not be loaded.</Alert>

  const shownSubject = subject ?? ticket.subject
  const shownDescription = description ?? ticket.description
  const selectedAssignee = assignee ?? ticket.assignee_id ?? ''
  const selectedAssignmentGroup = assignmentGroup ?? ticket.assignment_group_id ?? ''
  const currentState = selectedState ?? ticket.state
  const canManage = isManager(user)
  const assignBody = { assignee_id: selectedAssignee || null, assignment_group_id: selectedAssignmentGroup || null }

  const runTriage = async () => {
    const result = await ai.mutateAsync({ path: 'triage', body: { subject: ticket.subject, description: ticket.description } })
    setAiOutput({ type: 'Triage suggestion', data: result })
  }
  const applyTriage = () => {
    if (aiOutput?.data) save.mutate({ impact: aiOutput.data.impact, urgency: aiOutput.data.urgency, category: aiOutput.data.category, assignment_group_id: aiOutput.data.assignment_group })
  }

  return (
    <Box sx={{ display: 'grid', gap: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
        <Typography variant="h5">{ticket.number}</Typography>
        <StatusChip value={ticket.state} />
        <PriorityBadge value={ticket.priority} />
        {ticket.major && <Chip color="error" label={`Major incident ${ticket.major_state || ''}`} />}
        {sla && <Chip color={sla.state === 'breached' ? 'error' : sla.state === 'breaching' ? 'warning' : 'info'} label={`${sla.type} SLA: ${sla.text}`} />}
      </Box>
      {message && <Alert severity={message.includes('failed') || message.includes('Insufficient') ? 'error' : 'info'} onClose={() => setMessage('')}>{message}</Alert>}
      <Grid container spacing={2}>
        <Grid item xs={12} lg={7}>
          <Card><CardContent sx={{ display: 'grid', gap: 2 }}>
            <Typography variant="h6">Details</Typography>
            <TextField label="Subject" value={shownSubject} onChange={(e) => setSubject(e.target.value)} fullWidth />
            <TextField label="Description" value={shownDescription} onChange={(e) => setDescription(e.target.value)} multiline minRows={5} fullWidth />
            <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
              <Button variant="contained" onClick={() => save.mutate({ subject: shownSubject, description: shownDescription })}>Save</Button>
              {recordType === 'incident' && <>
                <Button onClick={() => setResolveOpen(true)}>Resolve</Button>
                <Button onClick={() => action.mutate({ actionName: 'reopen' })}>Reopen</Button>
                {!ticket.major ? <Button color="error" onClick={() => action.mutate({ actionName: 'promote-major', body: {} })}>Promote major</Button> : <Button color="warning" onClick={() => action.mutate({ actionName: 'demote-major' })}>Close major</Button>}
                <TextField select size="small" label="Related incident" value={linkIncidentId} onChange={(e) => setLinkIncidentId(e.target.value)} sx={{ minWidth: 220 }}>
                  <MenuItem value="">Select incident</MenuItem>
                  {(incidentOptions?.items || []).filter((incident: any) => incident.id !== id).map((incident: any) => <MenuItem key={incident.id} value={incident.id}>{incident.number} — {incident.subject}</MenuItem>)}
                </TextField>
                <Button disabled={!linkIncidentId} onClick={() => action.mutate({ actionName: 'link-incident', body: { related_incident_id: linkIncidentId } })}>Link</Button>
                <Button disabled={!linkIncidentId} onClick={() => action.mutate({ actionName: 'link-incident', body: { related_incident_id: linkIncidentId, parent: true } })}>Make child</Button>
              </>}
              {editableStates[recordType] && <>
                <TextField select size="small" label="State" value={currentState} onChange={(e) => setSelectedState(e.target.value)} sx={{ minWidth: 150 }}>
                  {editableStates[recordType].map((state) => <MenuItem key={state} value={state}>{state.replaceAll('_', ' ')}</MenuItem>)}
                </TextField>
                <Button disabled={currentState === ticket.state} onClick={() => save.mutate({ state: currentState })}>Update state</Button>
              </>}
              <TextField select size="small" label="Assignee" value={selectedAssignee} onChange={(e) => setAssignee(e.target.value)} sx={{ minWidth: 170 }}>
                <MenuItem value="">Unassigned</MenuItem>
                {(userOptions?.items || []).filter((option: any) => (option.roles || []).some((role: string) => ['agent', 'manager', 'admin'].includes(role))).map((option: any) => <MenuItem key={option.id} value={option.id}>{option.name}</MenuItem>)}
              </TextField>
              <TextField select size="small" label="Group" value={selectedAssignmentGroup} onChange={(e) => setAssignmentGroup(e.target.value)} sx={{ minWidth: 170 }}>
                <MenuItem value="">No group</MenuItem>
                {(groupOptions?.items || []).map((option: any) => <MenuItem key={option.id} value={option.id}>{option.name}</MenuItem>)}
              </TextField>
              <Button onClick={() => recordType === 'incident' ? action.mutate({ actionName: 'assign', body: assignBody }) : save.mutate(assignBody)}>Assign</Button>
              {recordType === 'request' && <>
                {canManage && <Button onClick={() => action.mutate({ actionName: 'approve' })}>Approve</Button>}
                {canManage && <Button color="warning" onClick={() => action.mutate({ actionName: 'reject' })}>Reject</Button>}
                <Button onClick={() => action.mutate({ actionName: 'advance' })}>Advance</Button>
              </>}
              {recordType === 'problem' && <>
                <TextField select size="small" label="Incident" value={linkIncidentId} onChange={(e) => setLinkIncidentId(e.target.value)} sx={{ minWidth: 240 }}>
                  <MenuItem value="">Select incident</MenuItem>
                  {(incidentOptions?.items || []).map((incident: any) => <MenuItem key={incident.id} value={incident.id}>{incident.number} — {incident.subject}</MenuItem>)}
                </TextField>
                <Button disabled={!linkIncidentId} onClick={() => action.mutate({ actionName: 'link-incident', body: { incident_id: linkIncidentId } })}>Link incident</Button>
                <Button onClick={() => action.mutate({ actionName: 'mark-known-error' })}>Mark known error</Button>
              </>}
              {recordType === 'change' && <>
                <Button onClick={() => action.mutate({ actionName: 'submit' })}>Submit</Button>
                {canManage && <Button onClick={() => action.mutate({ actionName: 'approve' })}>Approve</Button>}
                {canManage && <Button color="warning" onClick={() => action.mutate({ actionName: 'reject' })}>Reject</Button>}
                <Button onClick={() => action.mutate({ actionName: 'implement' })}>Implement</Button>
                <Button onClick={() => action.mutate({ actionName: 'close' })}>Close</Button>
              </>}
            </Box>
            {recordType === 'change' && (
              <Stepper activeStep={Math.max(0, changeSteps.indexOf(ticket.state))} alternativeLabel>
                {changeSteps.map((step) => <Step key={step}><StepLabel>{step}</StepLabel></Step>)}
              </Stepper>
            )}
            <Divider />
            <Grid container spacing={2}>
              {ticket.impact && <Grid item xs={6}><Typography color="text.secondary">Impact</Typography><Typography>{ticket.impact}</Typography></Grid>}
              {ticket.urgency && <Grid item xs={6}><Typography color="text.secondary">Urgency</Typography><Typography>{ticket.urgency}</Typography></Grid>}
              {ticket.category && <Grid item xs={6}><Typography color="text.secondary">Category</Typography><Typography>{ticket.category}</Typography></Grid>}
              {ticket.risk && <Grid item xs={6}><Typography color="text.secondary">Risk</Typography><Typography>{ticket.risk}</Typography></Grid>}
              {ticket.root_cause && <Grid item xs={12}><Typography color="text.secondary">Root cause</Typography><Typography>{ticket.root_cause}</Typography></Grid>}
              {ticket.resolution_notes && <Grid item xs={12}><Typography color="text.secondary">Resolution</Typography><Typography>{ticket.resolution_notes}</Typography></Grid>}
              {ticket.variables && <Grid item xs={12}><Typography color="text.secondary">Request answers</Typography><pre style={{ whiteSpace: 'pre-wrap' }}>{JSON.stringify(ticket.variables, null, 2)}</pre></Grid>}
            </Grid>
          </CardContent></Card>
          {recordType === 'request' && (ticket as any).items?.length > 0 && (
            <Card sx={{ mt: 2 }}><CardContent>
              <Typography variant="h6" gutterBottom>Requested items</Typography>
              <List dense>
                {(ticket as any).items.map((item: any) => (
                  <ListItem key={item.id}>
                    <ListItemText primary={`${item.number} — ${item.subject}`} secondary={<StatusChip value={item.state} />} />
                  </ListItem>
                ))}
              </List>
            </CardContent></Card>
          )}
          {recordType === 'change' && (
            <Card sx={{ mt: 2 }}><CardContent>
              <Typography variant="h6" gutterBottom>Schedule conflicts</Typography>
              <List dense>
                {(conflicts?.items || []).map((item: any, index: number) => (
                  <ListItem key={item.id || index}>
                    <ListItemText primary={`${item.type}: ${item.subject || item.name || item.title || item.message}`} secondary={item.shared_ci_ids?.length ? `Shared CIs: ${item.shared_ci_ids.length}` : item.ci_id} />
                  </ListItem>
                ))}
                {(conflicts?.items || []).length === 0 && <Typography color="text.secondary">No conflicts detected for the planned window.</Typography>}
              </List>
            </CardContent></Card>
          )}
        </Grid>
        <Grid item xs={12} lg={5}>
          <Box sx={{ display: 'grid', gap: 2 }}>
            <Card><CardContent>
              <Typography variant="h6">AI assistance <AIBadge /></Typography>
              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', my: 2 }}>
                <Button size="small" startIcon={<SmartToyIcon />} onClick={runTriage}>Triage</Button>
                <Button size="small" onClick={async () => setAiOutput({ type: 'Summary', data: await ai.mutateAsync({ path: 'summarize', body: { record_type: recordType, record_id: id } }) })}>Summarize</Button>
                <Button size="small" onClick={async () => setAiOutput({ type: 'Suggested knowledge', data: await ai.mutateAsync({ path: 'suggest-kb', body: { subject: ticket.subject, description: ticket.description } }) })}>Suggest KB</Button>
                <Button size="small" onClick={async () => setAiOutput({ type: 'Similar incidents', data: await ai.mutateAsync({ path: 'similar-incidents', body: { subject: ticket.subject, description: ticket.description } }) })}>Similar</Button>
                <Button size="small" onClick={async () => setAiOutput({ type: 'Draft reply', data: await ai.mutateAsync({ path: 'draft-reply', body: { record_type: recordType, record_id: id } }) })}>Draft reply</Button>
              </Box>
              {aiOutput && (
                <Alert severity="info" icon={<SmartToyIcon />} sx={{ whiteSpace: 'pre-wrap' }}>
                  <strong>{aiOutput.type}</strong>
                  {aiOutput.type === 'Triage suggestion' && <Box>Category {aiOutput.data.category}, impact {aiOutput.data.impact}, urgency {aiOutput.data.urgency}<br /><Button size="small" onClick={applyTriage}>Apply triage</Button></Box>}
                  {aiOutput.type === 'Summary' && <Box>{aiOutput.data.summary}<br />{aiOutput.data.next_action}</Box>}
                  {aiOutput.type === 'Suggested knowledge' && <List dense>{(aiOutput.data.items || []).map((a: any) => <ListItem key={a.id}><ListItemText primary={a.title} secondary={a.category} /></ListItem>)}</List>}
                  {aiOutput.type === 'Similar incidents' && <Box>
                    {aiOutput.data.problem_candidate && <Alert severity="warning" sx={{ mb: 1 }}>Pattern detected: this may be a problem candidate.</Alert>}
                    <List dense>{(aiOutput.data.items || []).map((incident: any) => <ListItem key={incident.id}><ListItemText primary={`${incident.number} ${incident.subject}`} secondary={incident.state} /></ListItem>)}</List>
                    {(aiOutput.data.items || []).length === 0 && <Typography>No similar incidents found.</Typography>}
                  </Box>}
                  {aiOutput.type === 'Draft reply' && <Box>{aiOutput.data.draft}</Box>}
                </Alert>
              )}
            </CardContent></Card>
            <Card><CardContent>
              <Typography variant="h6">Work notes</Typography>
              <Box sx={{ display: 'flex', gap: 1, my: 2 }}>
                <TextField size="small" fullWidth value={note} onChange={(e) => setNote(e.target.value)} placeholder="Add a work note" />
                <Button variant="contained" onClick={() => { action.mutate({ actionName: 'work-notes', body: { note } }); setNote('') }} disabled={!note.trim()}>Add</Button>
              </Box>
              <List dense>
                {(ticket.work_notes || []).slice().reverse().map((item, index) => <ListItem key={index}><ListItemText primary={item.note} secondary={new Date(item.created_at).toLocaleString()} /></ListItem>)}
                {(ticket.work_notes || []).length === 0 && <Typography color="text.secondary">No work notes yet.</Typography>}
              </List>
            </CardContent></Card>
            <RecordCollaboration recordType={recordType} recordId={id} />
            <Card><CardContent>
              <Typography variant="h6">Activity timeline</Typography>
              <List dense>
                {(audit?.items || []).map((entry: any) => <ListItem key={entry.id}><ListItemText primary={`${entry.action} — ${new Date(entry.created_at).toLocaleString()}`} secondary={Object.keys(entry.changes || {}).join(', ') || entry.note || 'record created'} /></ListItem>)}
                {(audit?.items || []).length === 0 && <Typography color="text.secondary">No audit entries yet.</Typography>}
              </List>
            </CardContent></Card>
          </Box>
        </Grid>
      </Grid>
      <Dialog open={resolveOpen} onClose={() => setResolveOpen(false)} fullWidth>
        <DialogTitle>Resolve incident</DialogTitle>
        <DialogContent><TextField fullWidth multiline minRows={4} label="Resolution notes" value={resolution} onChange={(e) => setResolution(e.target.value)} sx={{ mt: 1 }} /></DialogContent>
        <DialogActions>
          <Button onClick={() => setResolveOpen(false)}>Cancel</Button>
          <Button variant="contained" disabled={!resolution.trim()} onClick={() => { action.mutate({ actionName: 'resolve', body: { resolution_notes: resolution, close_code: 'solved' } }); setResolveOpen(false) }}>Resolve</Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}
