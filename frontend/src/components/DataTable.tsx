import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert, Box, Button, Card, CircularProgress, Dialog, DialogActions, DialogContent,
  DialogTitle, FormControl, InputLabel, MenuItem,
  Paper, Select, Table, TableBody, TableCell, TableContainer, TableHead, TablePagination,
  TableRow, TableSortLabel, TextField, Toolbar, Typography
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import SearchIcon from '@mui/icons-material/Search'
import { getList, ListResponse, post } from '../api/client'

export type Column<T = any> = {
  key: string
  label: string
  sortable?: boolean
  render?: (row: T) => ReactNode
}

export type FilterField = {
  key: string
  label: string
  options?: string[]
}

type Props<T = any> = {
  title: string
  endpoint: string
  columns: Column<T>[]
  filterFields?: FilterField[]
  initialFilters?: Record<string, any>
  quickFilters?: Array<{ label: string; filters: Record<string, any> }>
  rowPath?: (row: T) => string
  createLabel?: string
  onCreate?: () => void
  actions?: (row: T) => ReactNode
  pageSize?: number
  initialQ?: string
  savedViewRoute?: string
}

const EMPTY_FILTERS: Record<string, any> = {}

export default function DataTable<T extends { id: string }>({ title, endpoint, columns, filterFields = [], initialFilters = EMPTY_FILTERS, quickFilters = [], rowPath, createLabel, onCreate, actions, pageSize = 10, initialQ = '', savedViewRoute }: Props<T>) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [page, setPage] = useState(0)
  const [rowsPerPage, setRowsPerPage] = useState(pageSize)
  const [qInput, setQInput] = useState(initialQ)
  const [q, setQ] = useState(initialQ)
  const [sort, setSort] = useState('-created_at')
  const [filters, setFilters] = useState<Record<string, any>>(initialFilters)
  const [viewDialogOpen, setViewDialogOpen] = useState(false)
  const [viewName, setViewName] = useState('My view')
  const [savingView, setSavingView] = useState(false)

  useEffect(() => {
    setQInput(initialQ)
    setQ(initialQ)
    setPage(0)
  }, [initialQ])

  useEffect(() => {
    setFilters(initialFilters)
    setPage(0)
  }, [initialFilters])

  const params = useMemo(() => ({ page: page + 1, page_size: rowsPerPage, sort, q, ...filters }), [page, rowsPerPage, sort, q, filters])
  const { data, isLoading, error } = useQuery<ListResponse<T>>({
    queryKey: ['table', endpoint, params],
    queryFn: () => getList<T>(endpoint, params)
  })
  const { data: savedViews } = useQuery({
    queryKey: ['saved-views', savedViewRoute],
    queryFn: () => getList('/saved-views', { route: savedViewRoute, page_size: 100 }),
    enabled: !!savedViewRoute
  })

  const setFilter = (key: string, value: string) => {
    setPage(0)
    setFilters((old) => ({ ...old, [key]: value || undefined }))
  }

  const applySavedView = (viewId: string) => {
    const view = (savedViews?.items || []).find((item: any) => item.id === viewId)
    if (!view) return
    const params = view.params || {}
    const { q: savedQ, sort: savedSort, ...savedFilters } = params
    setPage(0)
    setQInput(savedQ || '')
    setQ(savedQ || '')
    setSort(savedSort || '-created_at')
    setFilters(savedFilters)
  }

  const saveCurrentView = async () => {
    if (!viewName.trim()) return
    setSavingView(true)
    try {
      await post('/saved-views', {
        name: viewName.trim(),
        route: savedViewRoute,
        params: { ...filters, q, sort },
        columns: columns.map((column) => column.key)
      })
      queryClient.invalidateQueries({ queryKey: ['saved-views', savedViewRoute] })
      setViewDialogOpen(false)
    } finally {
      setSavingView(false)
    }
  }

  return (
    <Card>
      <Toolbar sx={{ gap: 2, flexWrap: 'wrap' }}>
        <Typography variant="h6" sx={{ flexGrow: 1 }}>{title}</Typography>
        {quickFilters.map((quick) => (
          <Button key={quick.label} size="small" variant="outlined" onClick={() => { setPage(0); setFilters({ ...initialFilters, ...quick.filters }) }}>{quick.label}</Button>
        ))}
        {savedViewRoute && (
          <>
            <FormControl size="small" sx={{ minWidth: 140 }}>
              <InputLabel>Saved view</InputLabel>
              <Select label="Saved view" value="" onChange={(e) => applySavedView(e.target.value)}>
                <MenuItem value="" disabled>Select view</MenuItem>
                {(savedViews?.items || []).map((view: any) => <MenuItem key={view.id} value={view.id}>{view.name}</MenuItem>)}
              </Select>
            </FormControl>
            <Button size="small" onClick={() => { setViewName('My view'); setViewDialogOpen(true) }}>Save view</Button>
          </>
        )}
        <TextField
          size="small"
          placeholder="Search"
          value={qInput}
          onChange={(e) => setQInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') { setPage(0); setQ(qInput) } }}
          InputProps={{ endAdornment: <SearchIcon color="action" /> }}
        />
        {createLabel && <Button variant="contained" startIcon={<AddIcon />} onClick={onCreate}>{createLabel}</Button>}
      </Toolbar>
      {filterFields.length > 0 && (
        <Box sx={{ px: 2, pb: 2, display: 'flex', gap: 2, flexWrap: 'wrap' }}>
          {filterFields.map((field) => (
            <FormControl key={field.key} size="small" sx={{ minWidth: 150 }}>
              <InputLabel>{field.label}</InputLabel>
              <Select label={field.label} value={filters[field.key] || ''} onChange={(e) => setFilter(field.key, e.target.value)}>
                <MenuItem value="">All</MenuItem>
                {(field.options || []).map((option) => <MenuItem key={option} value={option}>{option.replaceAll('_', ' ')}</MenuItem>)}
              </Select>
            </FormControl>
          ))}
        </Box>
      )}
      {error && <Alert severity="error" sx={{ m: 2 }}>Could not load records.</Alert>}
      {isLoading ? <Box sx={{ display: 'grid', placeItems: 'center', p: 6 }}><CircularProgress /></Box> : (
        <>
          <TableContainer component={Paper} elevation={0}>
            <Table size="small">
              <TableHead>
                <TableRow>
                  {columns.map((column) => (
                    <TableCell key={column.key}>
                      {column.sortable === false ? column.label : (
                        <TableSortLabel
                          active={sort.replace('-', '') === column.key}
                          direction={sort.startsWith('-') ? 'desc' : 'asc'}
                          onClick={() => setSort((old) => old === column.key ? `-${column.key}` : column.key)}
                        >{column.label}</TableSortLabel>
                      )}
                    </TableCell>
                  ))}
                  {actions && <TableCell>Actions</TableCell>}
                </TableRow>
              </TableHead>
              <TableBody>
                {(data?.items || []).map((row) => (
                  <TableRow key={row.id} hover sx={{ cursor: rowPath ? 'pointer' : 'default' }} onClick={() => rowPath && navigate(rowPath(row))}>
                    {columns.map((column) => <TableCell key={column.key}>{column.render ? column.render(row) : String((row as any)[column.key] ?? '—')}</TableCell>)}
                    {actions && <TableCell onClick={(e) => e.stopPropagation()}>{actions(row)}</TableCell>}
                  </TableRow>
                ))}
                {(data?.items || []).length === 0 && (
                  <TableRow><TableCell colSpan={columns.length + (actions ? 1 : 0)} align="center" sx={{ py: 6 }}><Typography color="text.secondary">No records found</Typography></TableCell></TableRow>
                )}
              </TableBody>
            </Table>
          </TableContainer>
          <TablePagination
            component="div"
            count={data?.total || 0}
            page={page}
            onPageChange={(_, p) => setPage(p)}
            rowsPerPage={rowsPerPage}
            onRowsPerPageChange={(e) => { setRowsPerPage(parseInt(e.target.value)); setPage(0) }}
            rowsPerPageOptions={[10, 25, 50]}
          />
        </>
      )}
      <Dialog open={viewDialogOpen} onClose={() => setViewDialogOpen(false)} fullWidth maxWidth="xs">
        <DialogTitle>Save view</DialogTitle>
        <DialogContent>
          <TextField
            autoFocus
            fullWidth
            label="View name"
            value={viewName}
            onChange={(e) => setViewName(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') saveCurrentView() }}
            sx={{ mt: 1 }}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setViewDialogOpen(false)}>Cancel</Button>
          <Button variant="contained" onClick={saveCurrentView} disabled={savingView || !viewName.trim()}>Save</Button>
        </DialogActions>
      </Dialog>
    </Card>
  )
}
