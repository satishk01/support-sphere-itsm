import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert, Box, Button, Card, CardContent, Checkbox, FormControlLabel, List,
  ListItem, ListItemText, MenuItem, Tab, Tabs, TextField, Typography
} from '@mui/material'
import AttachFileIcon from '@mui/icons-material/AttachFile'
import DownloadIcon from '@mui/icons-material/Download'
import { api, errorMessage, getList, patch, post } from '../api/client'
import { StatusChip } from './StatusChip'

type Props = {
  recordType: string
  recordId: string
  portal?: boolean
}

function fileToBase64(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1] || '')
    reader.onerror = reject
    reader.readAsDataURL(file)
  })
}

export default function RecordCollaboration({ recordType, recordId, portal = false }: Props) {
  const queryClient = useQueryClient()
  const [tab, setTab] = useState(0)
  const [comment, setComment] = useState('')
  const [internal, setInternal] = useState(false)
  const [taskSubject, setTaskSubject] = useState('')
  const [message, setMessage] = useState('')

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['activities', recordType, recordId] })
    queryClient.invalidateQueries({ queryKey: ['attachments', recordType, recordId] })
    queryClient.invalidateQueries({ queryKey: ['tasks', recordType, recordId] })
    queryClient.invalidateQueries({ queryKey: ['approvals', recordType, recordId] })
    queryClient.invalidateQueries({ queryKey: [recordType, recordId] })
  }
  const { data: activities } = useQuery({
    queryKey: ['activities', recordType, recordId],
    queryFn: () => getList('/activities', { record_type: recordType, record_id: recordId, page_size: 100 }),
    enabled: tab === 0
  })
  const { data: attachments } = useQuery({
    queryKey: ['attachments', recordType, recordId],
    queryFn: () => getList('/attachments', { record_type: recordType, record_id: recordId, page_size: 100 }),
    enabled: tab === 1
  })
  const { data: tasks } = useQuery({
    queryKey: ['tasks', recordType, recordId],
    queryFn: () => getList('/tasks', { parent_type: recordType, parent_id: recordId, page_size: 100 }),
    enabled: tab === 2 && !portal
  })
  const { data: approvals } = useQuery({
    queryKey: ['approvals', recordType, recordId],
    queryFn: () => getList('/approvals', { record_type: recordType, record_id: recordId, page_size: 100 }),
    enabled: tab === 3 && !portal
  })

  const addComment = useMutation({
    mutationFn: () => post('/activities', {
      record_type: recordType,
      record_id: recordId,
      body: comment,
      type: internal ? 'work_note' : 'customer_comment'
    }),
    onSuccess: () => { setComment(''); setInternal(false); invalidate() },
    onError: (err) => setMessage(errorMessage(err))
  })
  const upload = useMutation({
    mutationFn: async (file: File) => post('/attachments', {
      record_type: recordType,
      record_id: recordId,
      filename: file.name,
      content_type: file.type || 'application/octet-stream',
      content_base64: await fileToBase64(file)
    }),
    onSuccess: invalidate,
    onError: (err) => setMessage(errorMessage(err))
  })
  const createTask = useMutation({
    mutationFn: () => post('/tasks', { parent_type: recordType, parent_id: recordId, subject: taskSubject }),
    onSuccess: () => { setTaskSubject(''); invalidate() },
    onError: (err) => setMessage(errorMessage(err))
  })
  const updateTask = useMutation({
    mutationFn: ({ id, state }: { id: string; state: string }) => patch(`/tasks/${id}`, { state }),
    onSuccess: invalidate,
    onError: (err) => setMessage(errorMessage(err))
  })
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: 'approved' | 'rejected' }) => post(`/approvals/${id}/decision`, { decision }),
    onSuccess: invalidate,
    onError: (err) => setMessage(errorMessage(err))
  })

  const download = async (attachment: any) => {
    const response = await api.get(`/attachments/${attachment.id}/download`, { responseType: 'blob' })
    const url = URL.createObjectURL(response.data)
    const link = document.createElement('a')
    link.href = url
    link.download = attachment.filename
    link.click()
    URL.revokeObjectURL(url)
  }

  return (
    <Card><CardContent>
      <Typography variant="h6">Collaboration</Typography>
      <Tabs value={tab} onChange={(_, value) => setTab(value)} sx={{ mb: 2 }}>
        <Tab label="Comments" />
        <Tab label="Attachments" />
        {!portal && <Tab label="Tasks" />}
        {!portal && <Tab label="Approvals" />}
      </Tabs>
      {message && <Alert severity="error" sx={{ mb: 2 }} onClose={() => setMessage('')}>{message}</Alert>}
      {tab === 0 && <>
        <Box sx={{ display: 'grid', gap: 1, mb: 2 }}>
          <TextField size="small" multiline minRows={2} label={portal ? 'Add an update' : 'Add comment or work note'} value={comment} onChange={(e) => setComment(e.target.value)} />
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            {!portal && <FormControlLabel control={<Checkbox checked={internal} onChange={(e) => setInternal(e.target.checked)} />} label="Internal note" />}
            <Button variant="contained" disabled={!comment.trim() || addComment.isPending} onClick={() => addComment.mutate()}>Post</Button>
          </Box>
        </Box>
        <List dense>
          {(activities?.items || []).slice().reverse().map((item: any) => (
            <ListItem key={item.id}>
              <ListItemText
                primary={item.body}
                secondary={`${item.type.replaceAll('_', ' ')} • ${new Date(item.created_at).toLocaleString()}`}
              />
            </ListItem>
          ))}
          {(activities?.items || []).length === 0 && <Typography color="text.secondary">No comments yet.</Typography>}
        </List>
      </>}
      {tab === 1 && <>
        <Button component="label" variant="outlined" startIcon={<AttachFileIcon />} disabled={upload.isPending} sx={{ mb: 2 }}>
          Upload file
          <input hidden type="file" onChange={(e) => e.target.files?.[0] && upload.mutate(e.target.files[0])} />
        </Button>
        <List dense>
          {(attachments?.items || []).map((item: any) => (
            <ListItem key={item.id} secondaryAction={<Button size="small" startIcon={<DownloadIcon />} onClick={() => download(item)}>Download</Button>}>
              <ListItemText primary={item.filename} secondary={`${Math.ceil((item.size || 0) / 1024)} KB • ${new Date(item.created_at).toLocaleString()}`} />
            </ListItem>
          ))}
          {(attachments?.items || []).length === 0 && <Typography color="text.secondary">No attachments yet.</Typography>}
        </List>
      </>}
      {!portal && tab === 2 && <>
        <Box sx={{ display: 'flex', gap: 1, mb: 2 }}>
          <TextField size="small" fullWidth label="New task" value={taskSubject} onChange={(e) => setTaskSubject(e.target.value)} />
          <Button variant="contained" disabled={!taskSubject.trim() || createTask.isPending} onClick={() => createTask.mutate()}>Add</Button>
        </Box>
        <List dense>
          {(tasks?.items || []).map((item: any) => (
            <ListItem key={item.id} secondaryAction={
              <TextField select size="small" value={item.state} onChange={(e) => updateTask.mutate({ id: item.id, state: e.target.value })} sx={{ minWidth: 130 }}>
                {['open', 'in_progress', 'blocked', 'completed', 'cancelled'].map((state) => <MenuItem key={state} value={state}>{state.replaceAll('_', ' ')}</MenuItem>)}
              </TextField>
            }>
              <ListItemText primary={item.subject} secondary={item.due_at ? `Due ${new Date(item.due_at).toLocaleString()}` : item.description} />
            </ListItem>
          ))}
          {(tasks?.items || []).length === 0 && <Typography color="text.secondary">No tasks yet.</Typography>}
        </List>
      </>}
      {!portal && tab === 3 && <List dense>
        {(approvals?.items || []).map((item: any) => (
          <ListItem key={item.id} secondaryAction={item.state === 'requested' && (
            <Box sx={{ display: 'flex', gap: 1 }}>
              <Button size="small" color="success" onClick={() => decide.mutate({ id: item.id, decision: 'approved' })}>Approve</Button>
              <Button size="small" color="warning" onClick={() => decide.mutate({ id: item.id, decision: 'rejected' })}>Reject</Button>
            </Box>
          )}>
            <ListItemText primary={`${item.stage} approval`} secondary={<StatusChip value={item.state} />} />
          </ListItem>
        ))}
        {(approvals?.items || []).length === 0 && <Typography color="text.secondary">No approvals yet.</Typography>}
      </List>}
    </CardContent></Card>
  )
}
