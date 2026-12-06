import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert, Box, Button, Card, CardContent, Chip, Grid, MenuItem, Paper, Table,
  TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography
} from '@mui/material'
import { api, errorMessage, getList, getOne, post } from '../../api/client'

const defaultForm = {
  name: 'Ad-hoc report',
  record_type: 'incident',
  group_by: '',
  date_field: '',
  date_bucket: 'day',
  chart_type: 'table',
  metrics: ['count'],
  filters: '{}',
  columns: ''
}

function buildPayload(form: Record<string, any>) {
  let filters = {}
  try {
    filters = JSON.parse(form.filters || '{}')
  } catch {
    throw new Error('Filters must be valid JSON')
  }
  return {
    name: form.name || 'Ad-hoc report',
    record_type: form.record_type,
    filters,
    group_by: form.group_by || null,
    date_field: form.date_field || null,
    date_bucket: form.date_bucket,
    metrics: form.metrics,
    columns: String(form.columns || '').split(',').map((item) => item.trim()).filter(Boolean),
    chart_type: form.chart_type
  }
}

function ResultTable({ result }: { result: any }) {
  const rows = result?.groups?.length ? result.groups : []
  const columns = rows.length ? Object.keys(rows[0]) : []
  return (
    <Card>
      <CardContent>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2, flexWrap: 'wrap' }}>
          <Typography variant="h6" sx={{ flexGrow: 1 }}>{result?.name || 'Report result'}</Typography>
          <Chip label={`${result?.total || 0} rows`} />
          {result?.group_by && <Chip variant="outlined" label={`Grouped by ${result.group_by}`} />}
        </Box>
        <TableContainer component={Paper} elevation={0}>
          <Table size="small">
            <TableHead><TableRow>{columns.map((column) => <TableCell key={column}>{column}</TableCell>)}</TableRow></TableHead>
            <TableBody>
              {rows.map((row: any, index: number) => (
                <TableRow key={index}>{columns.map((column) => <TableCell key={column}>{String(row[column] ?? '—')}</TableCell>)}</TableRow>
              ))}
              {rows.length === 0 && <TableRow><TableCell>No grouped data. Adjust the report or run it without grouping.</TableCell></TableRow>}
            </TableBody>
          </Table>
        </TableContainer>
        {!!result?.rows?.length && (
          <>
            <Typography variant="subtitle2" sx={{ mt: 3, mb: 1 }}>Record preview</Typography>
            <TableContainer component={Paper} elevation={0} sx={{ maxHeight: 360 }}>
              <Table size="small" stickyHeader>
                <TableHead><TableRow>{result.columns.map((column: string) => <TableCell key={column}>{column}</TableCell>)}</TableRow></TableHead>
                <TableBody>
                  {result.rows.slice(0, 25).map((row: any, index: number) => (
                    <TableRow key={index}>{result.columns.map((column: string) => <TableCell key={column}>{String(row[column] ?? '—')}</TableCell>)}</TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          </>
        )}
      </CardContent>
    </Card>
  )
}

export default function ReportsPage() {
  const queryClient = useQueryClient()
  const [form, setForm] = useState<Record<string, any>>(defaultForm)
  const [result, setResult] = useState<any | null>(null)
  const [error, setError] = useState('')
  const { data: catalog } = useQuery({ queryKey: ['report-catalog'], queryFn: () => getOne('/report-catalog') })
  const { data: reports } = useQuery({ queryKey: ['reports'], queryFn: () => getList('/reports', { page_size: 100 }) })

  const run = useMutation({
    mutationFn: (payload: Record<string, any>) => post('/reports/run', payload),
    onSuccess: (data) => { setResult(data); setError('') },
    onError: (err) => setError(errorMessage(err))
  })
  const save = useMutation({
    mutationFn: (payload: Record<string, any>) => post('/reports', payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['reports'] }),
    onError: (err) => setError(errorMessage(err))
  })
  const runSaved = useMutation({
    mutationFn: (reportId: string) => post(`/reports/${reportId}/run`),
    onSuccess: (data) => { setResult(data); setError('') },
    onError: (err) => setError(errorMessage(err))
  })

  const payload = useMemo(() => {
    try { return buildPayload(form) } catch { return null }
  }, [form])

  const exportReport = async (report: any) => {
    const response = await api.get(`/reports/${report.id}/export`, { responseType: 'blob' })
    const url = URL.createObjectURL(response.data)
    const link = document.createElement('a')
    link.href = url
    link.download = `${report.name}.csv`
    link.click()
    URL.revokeObjectURL(url)
  }

  const update = (key: string, value: any) => setForm((old) => ({ ...old, [key]: value }))
  const actionError = error || (payload ? '' : 'Filters must be valid JSON')

  return (
    <Box sx={{ display: 'grid', gap: 2 }}>
      <Typography variant="h4">Reports</Typography>
      {actionError && <Alert severity="error" onClose={() => setError('')}>{actionError}</Alert>}
      <Grid container spacing={2}>
        <Grid item xs={12} md={4}>
          <Card><CardContent sx={{ display: 'grid', gap: 2 }}>
            <Typography variant="h6">Report builder</Typography>
            <TextField label="Name" value={form.name} onChange={(e) => update('name', e.target.value)} />
            <TextField select label="Record type" value={form.record_type} onChange={(e) => update('record_type', e.target.value)}>
              {(catalog?.record_types || []).map((type: string) => <MenuItem key={type} value={type}>{type}</MenuItem>)}
            </TextField>
            <TextField label="Group by field" value={form.group_by} helperText="Examples: priority, state, category, assignment_group_id" onChange={(e) => update('group_by', e.target.value)} />
            <TextField label="Date field" value={form.date_field} helperText="Optional series field, e.g. created_at" onChange={(e) => update('date_field', e.target.value)} />
            <TextField select label="Date bucket" value={form.date_bucket} onChange={(e) => update('date_bucket', e.target.value)}>
              {(catalog?.date_buckets || []).map((bucket: string) => <MenuItem key={bucket} value={bucket}>{bucket}</MenuItem>)}
            </TextField>
            <TextField select SelectProps={{ multiple: true }} label="Metrics" value={form.metrics} onChange={(e) => update('metrics', e.target.value)}>
              {(catalog?.metrics || []).map((metric: string) => <MenuItem key={metric} value={metric}>{metric}</MenuItem>)}
            </TextField>
            <TextField select label="Output" value={form.chart_type} onChange={(e) => update('chart_type', e.target.value)}>
              {(catalog?.chart_types || []).map((type: string) => <MenuItem key={type} value={type}>{type}</MenuItem>)}
            </TextField>
            <TextField label="Filters JSON" value={form.filters} multiline minRows={4} helperText='Example: {"open":true,"priority":"1"}' onChange={(e) => update('filters', e.target.value)} />
            <TextField label="Columns" value={form.columns} helperText="Comma-separated; blank uses defaults" onChange={(e) => update('columns', e.target.value)} />
            <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
              <Button variant="contained" disabled={!payload || run.isPending} onClick={() => payload && run.mutate(payload)}>Run</Button>
              <Button variant="outlined" disabled={!payload || save.isPending} onClick={() => payload && save.mutate({ ...payload, shared: false, active: true })}>Save report</Button>
            </Box>
          </CardContent></Card>
        </Grid>
        <Grid item xs={12} md={8}>
          <Card><CardContent>
            <Typography variant="h6" gutterBottom>Saved reports</Typography>
            <Box sx={{ display: 'grid', gap: 1 }}>
              {(reports?.items || []).map((report: any) => (
                <Box key={report.id} sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                  <Typography sx={{ flexGrow: 1 }}>{report.name}</Typography>
                  <Chip size="small" label={report.record_type} />
                  {report.group_by && <Chip size="small" variant="outlined" label={report.group_by} />}
                  <Button size="small" onClick={() => runSaved.mutate(report.id)}>Run</Button>
                  <Button size="small" onClick={() => exportReport(report)}>CSV</Button>
                </Box>
              ))}
              {(reports?.items || []).length === 0 && <Typography color="text.secondary">No saved reports yet.</Typography>}
            </Box>
          </CardContent></Card>
        </Grid>
      </Grid>
      {result && <ResultTable result={result} />}
    </Box>
  )
}
