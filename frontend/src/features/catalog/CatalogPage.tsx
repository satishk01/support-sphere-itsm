import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Alert, Box, Button, Card, CardActions, CardContent, Checkbox, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, Grid, MenuItem, TextField, Typography } from '@mui/material'
import { errorMessage, getList, post } from '../../api/client'

export default function CatalogPage() {
  const navigate = useNavigate()
  const [selected, setSelected] = useState<any>(null)
  const [values, setValues] = useState<Record<string, any>>({})
  const [error, setError] = useState('')
  const { data } = useQuery({ queryKey: ['catalog'], queryFn: () => getList('/catalog', { page_size: 100 }) })
  const submit = useMutation({
    mutationFn: () => post('/requests', { catalog_item_id: selected.id, variables: values }),
    onSuccess: () => { setSelected(null); navigate('/portal/my-requests') },
    onError: (err) => setError(errorMessage(err))
  })
  const categories = useMemo(() => Array.from(new Set((data?.items || []).map((x: any) => x.category || 'General'))), [data])
  const missingRequired = (selected?.variable_schema || []).some((field: any) => {
    if (!field.required) return false
    const value = values[field.name]
    return value === undefined || value === null || (typeof value === 'string' && !value.trim())
  })
  return (
    <Box sx={{ display: 'grid', gap: 3 }}>
      <Box>
        <Typography variant="h4" gutterBottom>How can we help?</Typography>
        <Typography color="text.secondary">Browse the service catalog and submit a request. Track progress in My requests.</Typography>
      </Box>
      {categories.map((category) => (
        <Box key={category}>
          <Typography variant="h6" sx={{ mb: 1 }}>{category}</Typography>
          <Grid container spacing={2}>
            {(data?.items || []).filter((item: any) => (item.category || 'General') === category).map((item: any) => (
              <Grid item xs={12} md={4} key={item.id}>
                <Card sx={{ height: '100%' }}>
                  <CardContent>
                    <Typography variant="h6">{item.name}</Typography>
                    <Typography color="text.secondary">{item.short_description}</Typography>
                  </CardContent>
                  <CardActions><Button variant="contained" onClick={() => { setSelected(item); setValues({}); setError('') }}>Request</Button></CardActions>
                </Card>
              </Grid>
            ))}
          </Grid>
        </Box>
      ))}
      <Dialog open={!!selected} onClose={() => setSelected(null)} fullWidth maxWidth="sm">
        <DialogTitle>Request {selected?.name}</DialogTitle>
        <DialogContent sx={{ display: 'grid', gap: 2, pt: 2 }}>
          {error && <Alert severity="error">{error}</Alert>}
          <Typography color="text.secondary">{selected?.description || selected?.short_description}</Typography>
          {(selected?.variable_schema || []).map((field: any) => {
            if (field.type === 'select') return <TextField key={field.name} select label={field.label} required={field.required} value={values[field.name] || ''} onChange={(e) => setValues({ ...values, [field.name]: e.target.value })}>{(field.options || []).map((o: string) => <MenuItem key={o} value={o}>{o}</MenuItem>)}</TextField>
            if (field.type === 'boolean') return <FormControlLabel key={field.name} control={<Checkbox checked={!!values[field.name]} onChange={(e) => setValues({ ...values, [field.name]: e.target.checked })} />} label={field.label} />
            return <TextField key={field.name} type={field.type === 'date' ? 'date' : 'text'} InputLabelProps={field.type === 'date' ? { shrink: true } : undefined} label={field.label} required={field.required} multiline={field.type === 'textarea'} minRows={field.type === 'textarea' ? 3 : 1} value={values[field.name] || ''} onChange={(e) => setValues({ ...values, [field.name]: e.target.value })} />
          })}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setSelected(null)}>Cancel</Button>
          <Button variant="contained" disabled={submit.isPending || missingRequired} onClick={() => submit.mutate()}>Submit request</Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}
