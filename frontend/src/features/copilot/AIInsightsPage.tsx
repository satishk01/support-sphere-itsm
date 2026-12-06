import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  Alert, Box, Button, Card, CardContent, Chip, Grid, Table, TableBody, TableCell,
  TableHead, TableRow, TextField, Typography
} from '@mui/material'
import { getOne, post, errorMessage } from '../../api/client'

type Insight = { type: string; severity: 'info' | 'warning' | 'critical'; title: string; detail: string; link: string }
type AskResult = {
  answer: string
  spec: Record<string, any>
  total: number
  groups: Array<Record<string, any>>
  series: Array<Record<string, any>>
  columns: string[]
  rows: Array<Record<string, any>>
  chart_type: string
}

const severityColor = { critical: 'error', warning: 'warning', info: 'info' } as const
const SUGGESTIONS = [
  'Open incidents by state',
  'Incidents by priority',
  'Trend of incidents per week',
  'Breached incidents',
  'Changes by risk',
  'Alerts by severity',
]

export default function AIInsightsPage() {
  const navigate = useNavigate()
  const [question, setQuestion] = useState('')
  const [asking, setAsking] = useState(false)
  const [result, setResult] = useState<AskResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const insights = useQuery<{ items: Insight[] }>({ queryKey: ['ai-insights'], queryFn: () => getOne('/ai/analytics/insights') })

  const ask = async (text?: string) => {
    const q = (text ?? question).trim()
    if (!q || asking) return
    setQuestion(q)
    setAsking(true)
    setError(null)
    try {
      setResult(await post<AskResult>('/ai/analytics/ask', { question: q }))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setAsking(false)
    }
  }

  const chartRows = result?.groups?.length ? result.groups : result?.series || []
  const maxCount = Math.max(1, ...chartRows.map((g) => g.count || 0))

  return (
    <Box sx={{ display: 'grid', gap: 2 }}>
      <Typography variant="h5">AI insights</Typography>

      <Card variant="outlined">
        <CardContent sx={{ display: 'grid', gap: 1.5 }}>
          <Typography variant="h6">Ask your data</Typography>
          <Box sx={{ display: 'flex', gap: 1 }}>
            <TextField
              size="small"
              fullWidth
              placeholder="e.g. open incidents by state, trend of changes per week, breached incidents"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') ask() }}
            />
            <Button variant="contained" onClick={() => ask()} disabled={asking || !question.trim()}>Ask</Button>
          </Box>
          <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
            {SUGGESTIONS.map((s) => <Chip key={s} size="small" variant="outlined" label={s} onClick={() => ask(s)} />)}
          </Box>
          {error && <Alert severity="error">{error}</Alert>}
          {result && (
            <Box sx={{ display: 'grid', gap: 1.5 }}>
              <Alert severity="info">{result.answer}</Alert>
              {result.chart_type !== 'table' && chartRows.length > 0 && (
                <Box sx={{ display: 'grid', gap: 0.5 }}>
                  {chartRows.slice(0, 10).map((g, i) => (
                    <Box key={i} sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                      <Typography variant="caption" sx={{ width: 160, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{g.key || g.bucket}</Typography>
                      <Box sx={{ flexGrow: 1, bgcolor: 'action.hover', borderRadius: 0.5, height: 18 }}>
                        <Box sx={{ width: `${(g.count / maxCount) * 100}%`, bgcolor: 'primary.main', height: '100%', borderRadius: 0.5, minWidth: 2 }} />
                      </Box>
                      <Typography variant="caption" sx={{ width: 40, textAlign: 'right' }}>{g.count}</Typography>
                    </Box>
                  ))}
                </Box>
              )}
              {result.rows.length > 0 && (
                <Table size="small">
                  <TableHead><TableRow>{result.columns.slice(0, 6).map((c) => <TableCell key={c}>{c}</TableCell>)}</TableRow></TableHead>
                  <TableBody>
                    {result.rows.slice(0, 8).map((row, i) => (
                      <TableRow key={i}>{result.columns.slice(0, 6).map((c) => <TableCell key={c}>{String(row[c] ?? '—')}</TableCell>)}</TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </Box>
          )}
        </CardContent>
      </Card>

      <Typography variant="h6">Operational signals</Typography>
      <Grid container spacing={2}>
        {(insights.data?.items || []).map((insight) => (
          <Grid item xs={12} sm={6} md={4} key={insight.type}>
            <Card variant="outlined" sx={{ cursor: insight.link ? 'pointer' : 'default', height: '100%' }} onClick={() => insight.link && navigate(insight.link)}>
              <CardContent>
                <Chip size="small" color={severityColor[insight.severity] || 'default'} label={insight.severity} sx={{ mb: 1 }} />
                <Typography variant="subtitle1">{insight.title}</Typography>
                <Typography variant="body2" color="text.secondary">{insight.detail}</Typography>
              </CardContent>
            </Card>
          </Grid>
        ))}
        {insights.data && !insights.data.items.length && (
          <Grid item xs={12}><Alert severity="success">No notable operational signals right now.</Alert></Grid>
        )}
      </Grid>
    </Box>
  )
}
