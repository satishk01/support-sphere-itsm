import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Box, Button, Card, CardContent, Chip, CircularProgress, Grid, List, ListItem, ListItemText, MenuItem, TextField, Typography } from '@mui/material'
import { del, errorMessage, getList, getOne, patch, post } from '../../api/client'
import { StatusChip } from '../../components/StatusChip'

export default function CIDetailPage() {
  const { id = '' } = useParams()
  const queryClient = useQueryClient()
  const [target, setTarget] = useState('')
  const [type, setType] = useState('depends_on')
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(false)
  const [form, setForm] = useState<any | null>(null)
  const navigate = useNavigate()
  const { data: ci, isLoading } = useQuery({ queryKey: ['ci', id], queryFn: () => getOne(`/cis/${id}`) })
  const { data: relationships } = useQuery({ queryKey: ['ci-relationships', id], queryFn: () => getOne(`/cis/${id}/relationships`) })
  const { data: impact } = useQuery({ queryKey: ['ci-impact', id], queryFn: () => getOne(`/cis/${id}/impact`) })
  const { data: allCis } = useQuery({ queryKey: ['ci-options'], queryFn: () => getList('/cis', { page_size: 200 }) })
  const { data: users } = useQuery({ queryKey: ['ci-user-options'], queryFn: () => getList('/users', { page_size: 200 }) })
  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['ci', id] })
    queryClient.invalidateQueries({ queryKey: ['ci-relationships', id] })
    queryClient.invalidateQueries({ queryKey: ['ci-impact', id] })
    queryClient.invalidateQueries({ queryKey: ['table', '/cis'] })
  }
  const addRel = useMutation({
    mutationFn: () => post(`/cis/${id}/relationships`, { type, target_ci_id: target }),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['ci-relationships', id] }); queryClient.invalidateQueries({ queryKey: ['ci-impact', id] }); setTarget('') },
    onError: (err) => setError(errorMessage(err))
  })
  const save = useMutation({
    mutationFn: async () => {
      let attributes = {}
      try {
        attributes = JSON.parse(form.attributes || '{}')
      } catch {
        throw new Error('Attributes must be valid JSON')
      }
      return patch(`/cis/${id}`, {
        name: form.name,
        ci_class: form.ci_class,
        status: form.status,
        attributes,
        owner_id: ci.owner_id,
        relationships: ci.relationships || [],
        active: ci.active ?? true
      })
    },
    onSuccess: () => { invalidate(); setEditing(false); setError('') },
    onError: (err) => setError(errorMessage(err))
  })
  const retire = useMutation({
    mutationFn: () => del(`/cis/${id}`),
    onSuccess: () => navigate('/cmdb'),
    onError: (err) => setError(errorMessage(err))
  })
  if (isLoading) return <CircularProgress />
  if (!ci) return <Alert severity="error">CI not found.</Alert>
  const startEdit = () => {
    setForm({ name: ci.name, ci_class: ci.ci_class, status: ci.status, attributes: JSON.stringify(ci.attributes || {}, null, 2) })
    setEditing(true)
  }
  return (
    <Box sx={{ display: 'grid', gap: 2 }}>
      <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
        <Typography variant="h5" sx={{ flexGrow: 1 }}>{ci.name}</Typography>
        <Chip label={ci.ci_class} />
        <StatusChip value={ci.status} />
        {editing ? <Button variant="contained" disabled={save.isPending} onClick={() => save.mutate()}>Save</Button> : <Button variant="contained" onClick={startEdit}>Edit</Button>}
        {editing && <Button onClick={() => setEditing(false)}>Cancel</Button>}
        <Button color="warning" disabled={retire.isPending} onClick={() => { if (window.confirm(`Retire ${ci.name}?`)) retire.mutate() }}>Retire</Button>
      </Box>
      {error && <Alert severity="error">{error}</Alert>}
      <Grid container spacing={2}>
        <Grid item xs={12} md={6}>
          <Card><CardContent sx={{ display: 'grid', gap: 2 }}>
            <Typography variant="h6">Attributes</Typography>
            {editing && form ? (
              <>
                <TextField label="Name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
                <TextField select label="Class" value={form.ci_class} onChange={(e) => setForm({ ...form, ci_class: e.target.value })}>
                  {['server', 'application', 'laptop', 'network', 'database'].map((x) => <MenuItem key={x} value={x}>{x}</MenuItem>)}
                </TextField>
                <TextField select label="Status" value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })}>
                  {['active', 'inactive', 'retired'].map((x) => <MenuItem key={x} value={x}>{x}</MenuItem>)}
                </TextField>
                <TextField label="Attributes JSON" value={form.attributes} onChange={(e) => setForm({ ...form, attributes: e.target.value })} multiline minRows={7} />
              </>
            ) : (
              <>
                <pre style={{ whiteSpace: 'pre-wrap' }}>{JSON.stringify(ci.attributes || {}, null, 2)}</pre>
                <Typography color="text.secondary">Owner: {(users?.items || []).find((user: any) => user.id === ci.owner_id)?.name || ci.owner_id || '—'}</Typography>
              </>
            )}
          </CardContent></Card>
        </Grid>
        <Grid item xs={12} md={6}>
          <Card><CardContent>
            <Typography variant="h6">Relationships</Typography>
            <List dense>
              {(relationships?.items || []).map((rel: any, index: number) => <ListItem key={index}><ListItemText primary={`${rel.type} → ${rel.target?.name || rel.target_ci_id}`} secondary={rel.target?.ci_class} /></ListItem>)}
              {(relationships?.items || []).length === 0 && <Typography color="text.secondary">No relationships.</Typography>}
            </List>
            <Box sx={{ display: 'flex', gap: 1, mt: 2 }}>
              <TextField select size="small" label="Type" value={type} onChange={(e) => setType(e.target.value)} sx={{ width: 160 }}>
                {['depends_on', 'runs_on', 'uses', 'hosts', 'connects_to'].map((x) => <MenuItem key={x} value={x}>{x}</MenuItem>)}
              </TextField>
              <TextField select size="small" label="Target CI" value={target} onChange={(e) => setTarget(e.target.value)} fullWidth>
                <MenuItem value="">Select target</MenuItem>
                {(allCis?.items || []).filter((option: any) => option.id !== id).map((option: any) => <MenuItem key={option.id} value={option.id}>{option.name} ({option.ci_class})</MenuItem>)}
              </TextField>
              <Button variant="contained" disabled={!target} onClick={() => addRel.mutate()}>Add</Button>
            </Box>
          </CardContent></Card>
        </Grid>
        <Grid item xs={12}>
          <Card><CardContent>
            <Typography variant="h6">Impact</Typography>
            <Grid container spacing={2}>
              <Grid item xs={12} md={4}><Typography color="text.secondary">Open linked incidents</Typography><List dense>{(impact?.incidents || []).map((x: any) => <ListItem key={x.id}><ListItemText primary={`${x.number} ${x.subject}`} /></ListItem>)}</List></Grid>
              <Grid item xs={12} md={4}><Typography color="text.secondary">Affected changes</Typography><List dense>{(impact?.changes || []).map((x: any) => <ListItem key={x.id}><ListItemText primary={`${x.number} ${x.subject}`} /></ListItem>)}</List></Grid>
              <Grid item xs={12} md={4}><Typography color="text.secondary">Dependent CIs</Typography><List dense>{(impact?.dependent_cis || []).map((x: any) => <ListItem key={x.id}><ListItemText primary={x.name} secondary={x.ci_class} /></ListItem>)}</List></Grid>
            </Grid>
          </CardContent></Card>
        </Grid>
      </Grid>
    </Box>
  )
}
