import { useState, type ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Box, Button, Checkbox, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, MenuItem, TextField } from '@mui/material'
import DataTable, { type Column } from '../../components/DataTable'
import { del, errorMessage, patch, post } from '../../api/client'

export type AdminField = {
  key: string
  label: string
  type?: 'text' | 'textarea' | 'select' | 'multiselect' | 'number' | 'boolean' | 'json' | 'list'
  options?: Array<string | { value: string; label: string }>
  required?: boolean
  requiredOnCreate?: boolean
  omitWhenBlank?: boolean
  helperText?: string
}

type Props = {
  title: string
  endpoint: string
  columns: Column[]
  fields: AdminField[]
  defaults?: Record<string, any>
  extraActions?: (row: any) => ReactNode
}

function defaultValue(field: AdminField) {
  if (field.type === 'boolean') return false
  if (field.type === 'multiselect') return []
  if (field.type === 'json') return field.key === 'variable_schema' ? '[]' : '{}'
  return ''
}

function parseList(value: any) {
  return String(value || '').split(',').map((item) => item.trim()).filter(Boolean)
}

export default function AdminCrudTable({ title, endpoint, columns, fields, defaults = {}, extraActions }: Props) {
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<any | null>(null)
  const [values, setValues] = useState<Record<string, any>>({})
  const [error, setError] = useState('')

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['table', endpoint] })
    queryClient.invalidateQueries({ queryKey: ['admin-user-options'] })
    queryClient.invalidateQueries({ queryKey: ['admin-group-options'] })
    queryClient.invalidateQueries({ queryKey: ['admin-service-options'] })
    queryClient.invalidateQueries({ queryKey: ['admin-ci-options'] })
    queryClient.invalidateQueries({ queryKey: ['admin-vendor-options'] })
    queryClient.invalidateQueries({ queryKey: ['admin-contract-options'] })
  }

  const openDialog = (row: any | null = null) => {
    const next: Record<string, any> = {}
    for (const field of fields) {
      const raw = row?.[field.key] ?? defaults[field.key] ?? defaultValue(field)
      if (field.type === 'json') next[field.key] = typeof raw === 'string' ? raw : JSON.stringify(raw ?? {}, null, 2)
      else if (field.type === 'list') next[field.key] = Array.isArray(raw) ? raw.join(', ') : String(raw || '')
      else next[field.key] = raw ?? defaultValue(field)
    }
    setEditing(row)
    setValues(next)
    setError('')
    setOpen(true)
  }

  const buildPayload = () => {
    const payload: Record<string, any> = {}
    for (const field of fields) {
      const raw = values[field.key]
      if (field.omitWhenBlank && (raw === '' || raw === undefined || raw === null)) continue
      if ((field.required || (field.requiredOnCreate && !editing)) && (raw === '' || raw === undefined || raw === null)) {
        throw new Error(`${field.label} is required`)
      }
      if (field.type === 'number') payload[field.key] = raw === '' ? undefined : Number(raw)
      else if (field.type === 'boolean') payload[field.key] = !!raw
      else if (field.type === 'list') payload[field.key] = parseList(raw)
      else if (field.type === 'json') {
        try {
          payload[field.key] = JSON.parse(raw || (field.key === 'variable_schema' ? '[]' : '{}'))
        } catch {
          throw new Error(`${field.label} must be valid JSON`)
        }
      } else if ((field.key.endsWith('_id') || field.key.endsWith('_at')) && raw === '') payload[field.key] = null
      else payload[field.key] = raw
    }
    return payload
  }

  const save = useMutation({
    mutationFn: async () => {
      const payload = buildPayload()
      return editing ? patch(`${endpoint}/${editing.id}`, payload) : post(endpoint, payload)
    },
    onSuccess: () => {
      setOpen(false)
      setEditing(null)
      invalidate()
    },
    onError: (err) => setError(errorMessage(err))
  })

  const retire = useMutation({
    mutationFn: (row: any) => del(`${endpoint}/${row.id}`),
    onSuccess: invalidate,
    onError: (err) => setError(errorMessage(err))
  })

  return (
    <>
      {error && !open && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
      <DataTable
        title={title}
        endpoint={endpoint}
        columns={columns}
        createLabel={`New ${title.replace(/s$/, '')}`}
        onCreate={() => openDialog()}
        actions={(row: any) => (
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
            {extraActions?.(row)}
            <Button size="small" onClick={() => openDialog(row)}>Edit</Button>
            <Button size="small" color="warning" disabled={row.active === false || retire.isPending} onClick={() => { if (window.confirm(`Deactivate ${row.name || row.email || row.title || 'this record'}?`)) retire.mutate(row) }}>Deactivate</Button>
          </Box>
        )}
      />
      <Dialog open={open} onClose={() => setOpen(false)} fullWidth maxWidth="sm">
        <DialogTitle>{editing ? 'Edit' : 'Create'} {title.replace(/s$/, '')}</DialogTitle>
        <DialogContent sx={{ display: 'grid', gap: 2, pt: 2 }}>
          {error && <Alert severity="error">{error}</Alert>}
          {fields.map((field) => {
            if (field.type === 'boolean') {
              return <FormControlLabel key={field.key} control={<Checkbox checked={!!values[field.key]} onChange={(e) => setValues({ ...values, [field.key]: e.target.checked })} />} label={field.label} />
            }
            if (field.type === 'select' || field.type === 'multiselect') {
              const multiple = field.type === 'multiselect'
              const value = multiple ? (Array.isArray(values[field.key]) ? values[field.key] : []) : (values[field.key] || '')
              return (
                <TextField key={field.key} select SelectProps={{ multiple }} label={field.label} value={value} required={field.required || (field.requiredOnCreate && !editing)} onChange={(e) => setValues({ ...values, [field.key]: e.target.value })}>
                  {(field.options || []).map((option) => {
                    const normalized = typeof option === 'string' ? { value: option, label: option } : option
                    return <MenuItem key={normalized.value} value={normalized.value}>{normalized.label}</MenuItem>
                  })}
                </TextField>
              )
            }
            return (
              <TextField
                key={field.key}
                label={field.label}
                type={field.type === 'number' ? 'number' : 'text'}
                value={values[field.key] ?? ''}
                required={field.required || (field.requiredOnCreate && !editing)}
                multiline={field.type === 'textarea' || field.type === 'json'}
                minRows={field.type === 'json' ? 6 : field.type === 'textarea' ? 3 : 1}
                helperText={field.helperText || (field.type === 'list' ? 'Comma-separated values' : field.type === 'json' ? 'JSON value' : undefined)}
                onChange={(e) => setValues({ ...values, [field.key]: e.target.value })}
              />
            )
          })}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpen(false)}>Cancel</Button>
          <Button variant="contained" disabled={save.isPending} onClick={() => save.mutate()}>{editing ? 'Save' : 'Create'}</Button>
        </DialogActions>
      </Dialog>
    </>
  )
}
