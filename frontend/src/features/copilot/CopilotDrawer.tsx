import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Box, Button, Chip, Divider, Drawer, Fab, IconButton, List, ListItem, ListItemText,
  Paper, TextField, Typography
} from '@mui/material'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import CloseIcon from '@mui/icons-material/Close'
import SendIcon from '@mui/icons-material/Send'
import { post, errorMessage } from '../../api/client'

type Message = {
  role: 'user' | 'assistant'
  content: string
  references?: Array<{ label: string; path?: string }>
  actions?: Array<{ label: string; path: string }>
  followUps?: string[]
  suggestedTicket?: { subject: string; description: string; category: string; impact: string; urgency: string }
}

const STARTERS = ['Show me operational insights', 'Open incidents by state', 'What needs my attention?']

export default function CopilotDrawer() {
  const [open, setOpen] = useState(false)
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [messages, setMessages] = useState<Message[]>([
    { role: 'assistant', content: "Hi — I'm your ITSM co-pilot. Ask me about tickets, run analytics like 'open incidents by priority', or say 'show me operational insights'.", followUps: STARTERS }
  ])
  const listRef = useRef<HTMLDivElement>(null)
  const navigate = useNavigate()

  const send = async (text?: string) => {
    const message = (text ?? input).trim()
    if (!message || busy) return
    setInput('')
    const history = messages.map((m) => ({ role: m.role, content: m.content }))
    setMessages((prev) => [...prev, { role: 'user', content: message }])
    setBusy(true)
    try {
      const res = await post('/ai/copilot/chat', { message, history })
      setMessages((prev) => [...prev, {
        role: 'assistant',
        content: res.answer || 'Done.',
        references: res.references || [],
        actions: res.suggested_actions || [],
        followUps: res.follow_ups || [],
        suggestedTicket: res.suggested_ticket,
      }])
    } catch (err) {
      setMessages((prev) => [...prev, { role: 'assistant', content: `Something went wrong: ${errorMessage(err)}` }])
    } finally {
      setBusy(false)
      setTimeout(() => listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: 'smooth' }), 50)
    }
  }

  return (
    <>
      <Fab color="primary" size="medium" onClick={() => setOpen(true)} sx={{ position: 'fixed', bottom: 24, right: 24, zIndex: 1300 }} aria-label="Open co-pilot">
        <SmartToyIcon />
      </Fab>
      <Drawer anchor="right" open={open} onClose={() => setOpen(false)} PaperProps={{ sx: { width: 400, display: 'flex', flexDirection: 'column' } }}>
        <Box sx={{ display: 'flex', alignItems: 'center', p: 2, gap: 1 }}>
          <SmartToyIcon color="primary" />
          <Typography variant="h6" sx={{ flexGrow: 1 }}>Co-pilot</Typography>
          <IconButton onClick={() => setOpen(false)}><CloseIcon /></IconButton>
        </Box>
        <Divider />
        <Box ref={listRef} sx={{ flexGrow: 1, overflow: 'auto', p: 2, display: 'grid', gap: 1.5, alignContent: 'start' }}>
          {messages.map((msg, idx) => (
            <Box key={idx} sx={{ display: 'flex', justifyContent: msg.role === 'user' ? 'flex-end' : 'flex-start' }}>
              <Paper variant={msg.role === 'user' ? 'elevation' : 'outlined'} sx={{ p: 1.5, maxWidth: '92%', bgcolor: msg.role === 'user' ? 'primary.main' : 'background.paper', color: msg.role === 'user' ? 'primary.contrastText' : 'text.primary' }}>
                <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>{msg.content}</Typography>
                {msg.suggestedTicket && (
                  <Box sx={{ mt: 1, p: 1, border: '1px dashed', borderColor: 'divider', borderRadius: 1 }}>
                    <Typography variant="caption" color="text.secondary">Suggested ticket</Typography>
                    <Typography variant="body2"><strong>{msg.suggestedTicket.subject}</strong></Typography>
                    <Typography variant="caption">Category: {msg.suggestedTicket.category} · Impact: {msg.suggestedTicket.impact} · Urgency: {msg.suggestedTicket.urgency}</Typography>
                  </Box>
                )}
                {!!msg.actions?.length && (
                  <Box sx={{ mt: 1, display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                    {msg.actions.map((action, i) => (
                      <Chip key={i} size="small" color="primary" variant="outlined" label={action.label} onClick={() => { navigate(action.path); setOpen(false) }} />
                    ))}
                  </Box>
                )}
                {!!msg.references?.length && msg.references.some((r) => r.path) && (
                  <List dense sx={{ mt: 0.5 }}>
                    {msg.references.filter((r) => r.path).slice(0, 4).map((ref, i) => (
                      <ListItem key={i} disablePadding sx={{ cursor: 'pointer' }} onClick={() => { navigate(ref.path!); setOpen(false) }}>
                        <ListItemText primary={ref.label} primaryTypographyProps={{ variant: 'caption', color: 'primary' }} />
                      </ListItem>
                    ))}
                  </List>
                )}
                {!!msg.followUps?.length && (
                  <Box sx={{ mt: 1, display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                    {msg.followUps.map((q, i) => (
                      <Chip key={i} size="small" variant="outlined" label={q} onClick={() => send(q)} />
                    ))}
                  </Box>
                )}
              </Paper>
            </Box>
          ))}
          {busy && <Typography variant="caption" color="text.secondary">Co-pilot is thinking…</Typography>}
        </Box>
        <Divider />
        <Box sx={{ p: 1.5, display: 'flex', gap: 1 }}>
          <TextField
            size="small"
            fullWidth
            placeholder="Ask about tickets, analytics, insights…"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') send() }}
            disabled={busy}
          />
          <Button variant="contained" onClick={() => send()} disabled={busy || !input.trim()} endIcon={<SendIcon />}>Send</Button>
        </Box>
      </Drawer>
    </>
  )
}
