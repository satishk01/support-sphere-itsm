import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Alert, Box, Button, Card, CardContent, Chip, CircularProgress, List, ListItem, ListItemText, TextField, Typography } from '@mui/material'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import { errorMessage, post } from '../../api/client'
import { AIBadge } from '../../components/StatusChip'

export default function AssistantPage() {
  const [message, setMessage] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<any>(null)
  const navigate = useNavigate()

  const ask = async () => {
    setLoading(true)
    setError('')
    try {
      setResult(await post('/ai/assistant', { message }))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }

  const openTicket = async () => {
    if (!result?.suggested_ticket) return
    try {
      const created = await post('/incidents', result.suggested_ticket)
      navigate('/portal/my-requests')
      return created
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return (
    <Box sx={{ display: 'grid', gap: 2, maxWidth: 850 }}>
      <Typography variant="h4">Self-service assistant <AIBadge /></Typography>
      <Typography color="text.secondary">Describe your issue. The assistant searches knowledge first and can pre-fill a ticket if needed.</Typography>
      {error && <Alert severity="error">{error}</Alert>}
      <Card><CardContent sx={{ display: 'grid', gap: 2 }}>
        <TextField multiline minRows={4} label="What is happening?" value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Example: VPN disconnects every few minutes" />
        <Button variant="contained" startIcon={loading ? <CircularProgress size={16} /> : <SmartToyIcon />} disabled={!message.trim() || loading} onClick={ask}>Ask assistant</Button>
      </CardContent></Card>
      {result && (
        <Card><CardContent sx={{ display: 'grid', gap: 2 }}>
          <Alert severity="info" icon={<SmartToyIcon />}>{result.answer}{result.demo_mode && <Chip size="small" label="demo mode" sx={{ ml: 1 }} />}</Alert>
          {(result.articles || []).length > 0 && <>
            <Typography variant="h6">Recommended articles</Typography>
            <List dense>{result.articles.map((a: any) => <ListItem key={a.id}><ListItemText primary={a.title} secondary={a.category} /></ListItem>)}</List>
          </>
          }
          {result.suggested_ticket && (
            <Box sx={{ p: 2, border: '1px solid #e5e7eb', borderRadius: 2 }}>
              <Typography variant="h6">Pre-filled ticket</Typography>
              <Typography><strong>{result.suggested_ticket.subject}</strong></Typography>
              <Typography color="text.secondary">{result.suggested_ticket.description}</Typography>
              <Typography variant="body2">Category {result.suggested_ticket.category} · impact {result.suggested_ticket.impact} · urgency {result.suggested_ticket.urgency}</Typography>
              <Button sx={{ mt: 2 }} variant="contained" onClick={openTicket}>Submit ticket</Button>
            </Box>
          )}
        </CardContent></Card>
      )}
    </Box>
  )
}
