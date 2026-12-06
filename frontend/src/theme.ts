import { createTheme } from '@mui/material/styles'

export const theme = createTheme({
  palette: {
    mode: 'light',
    primary: { main: '#175cd3' },
    secondary: { main: '#6941c6' },
    success: { main: '#067647' },
    warning: { main: '#b54708' },
    error: { main: '#b42318' },
    background: { default: '#f5f7fb', paper: '#ffffff' }
  },
  typography: {
    fontFamily: 'Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif',
    h5: { fontWeight: 700 },
    h6: { fontWeight: 700 }
  },
  shape: { borderRadius: 10 },
  components: {
    MuiButton: { styleOverrides: { root: { textTransform: 'none', fontWeight: 650 } } },
    MuiCard: { styleOverrides: { root: { boxShadow: '0 1px 3px rgba(16,24,40,.08)' } } },
    MuiTableCell: { styleOverrides: { head: { fontWeight: 700, background: '#f8fafc' } } }
  }
})

export const statusColor = (status?: string): 'default' | 'primary' | 'secondary' | 'error' | 'info' | 'success' | 'warning' => {
  if (!status) return 'default'
  if (['closed', 'completed', 'implemented', 'resolved', 'met', 'approved', 'published', 'active'].includes(status)) return 'success'
  if (['breached', 'rejected', 'retired'].includes(status)) return 'error'
  if (['breaching', 'on_hold', 'submitted', 'approval', 'known_error'].includes(status)) return 'warning'
  if (['in_progress', 'fulfillment', 'investigating', 'triage'].includes(status)) return 'info'
  return 'default'
}

export const priorityColor = (priority?: string) => {
  if (priority === '1') return 'error' as const
  if (priority === '2') return 'warning' as const
  if (priority === '3') return 'info' as const
  return 'default' as const
}
