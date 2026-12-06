import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, TextField } from '@mui/material'
import DataTable from '../components/DataTable'
import { post, errorMessage } from '../api/client'
import type { ModuleConfig } from '../features/moduleConfig'

export default function ModuleList({ config }: { config: ModuleConfig }) {
  const [searchParams] = useSearchParams()
  const [open, setOpen] = useState(false)
  const [values, setValues] = useState<Record<string, any>>({})
  const [error, setError] = useState('')
  const queryClient = useQueryClient()
  const searchString = searchParams.toString()
  const initialFilters = useMemo(() => {
    const params = new URLSearchParams(searchString)
    const keys = new Set([...(config.filterFields || []).map((field) => field.key), 'open', 'unassigned', 'major'])
    const result: Record<string, string> = {}
    keys.forEach((key) => {
      const value = params.get(key)
      if (value) result[key] = value
    })
    return result
  }, [searchString, config])
  const mutation = useMutation({
    mutationFn: (body: Record<string, any>) => post(config.endpoint, body),
    onSuccess: () => {
      setOpen(false)
      setValues({})
      setError('')
      queryClient.invalidateQueries({ queryKey: ['table', config.endpoint] })
    },
    onError: (err) => setError(errorMessage(err))
  })

  const submit = () => {
    const body = config.createTransform ? config.createTransform(values) : values
    mutation.mutate(body)
  }

  return (
    <>
      <DataTable
        title={config.title}
        endpoint={config.endpoint}
        columns={config.columns}
        filterFields={config.filterFields}
        initialFilters={initialFilters}
        quickFilters={config.quickFilters}
        rowPath={config.hasDetail === false ? undefined : (row) => `${config.basePath}/${row.id}`}
        createLabel={config.createLabel}
        onCreate={() => setOpen(true)}
        savedViewRoute={config.basePath}
        initialQ={searchParams.get('q') || ''}
      />
      <Dialog open={open} onClose={() => setOpen(false)} fullWidth maxWidth="sm">
        <DialogTitle>{config.createLabel}</DialogTitle>
        <DialogContent sx={{ display: 'grid', gap: 2, pt: 2 }}>
          {error && <Alert severity="error">{error}</Alert>}
          {(config.createFields || []).map((field) => field.type === 'select' ? (
            <TextField key={field.key} select label={field.label} value={values[field.key] || ''} required={field.required} onChange={(e) => setValues({ ...values, [field.key]: e.target.value })}>
              {(field.options || []).map((option) => <MenuItem key={option} value={option}>{option}</MenuItem>)}
            </TextField>
          ) : (
            <TextField key={field.key} label={field.label} value={values[field.key] || ''} required={field.required} multiline={field.type === 'textarea'} minRows={field.type === 'textarea' ? 4 : 1} onChange={(e) => setValues({ ...values, [field.key]: e.target.value })} />
          ))}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpen(false)}>Cancel</Button>
          <Button variant="contained" disabled={mutation.isPending} onClick={submit}>Create</Button>
        </DialogActions>
      </Dialog>
    </>
  )
}
