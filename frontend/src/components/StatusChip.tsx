import { Chip } from '@mui/material'
import { priorityColor, statusColor } from '../theme'

export function StatusChip({ value }: { value?: string }) {
  return <Chip size="small" color={statusColor(value)} label={(value || 'unknown').replaceAll('_', ' ')} variant={value ? 'filled' : 'outlined'} />
}

export function PriorityBadge({ value }: { value?: string }) {
  if (!value) return <Chip size="small" label="—" variant="outlined" />
  return <Chip size="small" color={priorityColor(value)} label={`P${value}`} />
}

export function AIBadge() {
  return <Chip size="small" color="secondary" variant="outlined" label="AI" sx={{ ml: 1 }} />
}
