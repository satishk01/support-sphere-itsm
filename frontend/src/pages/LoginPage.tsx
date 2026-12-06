import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { Alert, Box, Button, Card, CardContent, Container, TextField, Typography } from '@mui/material'
import { post, errorMessage } from '../api/client'
import { isAgent, useAuth } from '../store/auth'

export default function LoginPage() {
  const [email, setEmail] = useState('agent@example.com')
  const [password, setPassword] = useState('Password123!')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const login = useAuth((s) => s.login)
  const navigate = useNavigate()

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setLoading(true)
    setError('')
    try {
      const result = await post('/auth/login', { email, password })
      login(result.access_token, result.refresh_token, result.user)
      navigate(isAgent(result.user) ? '/' : '/portal')
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }

  return (
    <Box sx={{ minHeight: '100vh', display: 'grid', placeItems: 'center', bgcolor: '#eef4ff' }}>
      <Container maxWidth="sm">
        <Card>
          <CardContent sx={{ p: 4 }}>
            <Typography variant="h5" gutterBottom>SupportSphere ITSM</Typography>
            <Typography color="text.secondary" sx={{ mb: 3 }}>Sign in to the service desk workspace or self-service portal.</Typography>
            {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}
            <Box component="form" onSubmit={submit} sx={{ display: 'grid', gap: 2 }}>
              <TextField label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required fullWidth />
              <TextField label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required fullWidth />
              <Button type="submit" variant="contained" size="large" disabled={loading}>{loading ? 'Signing in…' : 'Sign in'}</Button>
            </Box>
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 3 }}>
              Demo users: admin@example.com, manager@example.com, agent@example.com, user@example.com — password Password123!
            </Typography>
          </CardContent>
        </Card>
      </Container>
    </Box>
  )
}
