import { Navigate, NavLink, Outlet, useNavigate } from 'react-router-dom'
import { AppBar, Box, Button, Container, Toolbar, Typography } from '@mui/material'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import NotificationsMenu from '../components/NotificationsMenu'
import { useAuth } from '../store/auth'

export default function PortalShell() {
  const { user, clear } = useAuth()
  const navigate = useNavigate()
  if (!user) return <Navigate to="/login" replace />
  return (
    <Box sx={{ minHeight: '100vh', bgcolor: 'background.default' }}>
      <AppBar position="static" elevation={1}>
        <Toolbar sx={{ gap: 2 }}>
          <Typography variant="h6">SupportSphere Portal</Typography>
          <Button color="inherit" component={NavLink} to="/portal" end>Catalog</Button>
          <Button color="inherit" component={NavLink} to="/portal/my-requests">My requests</Button>
          <Button color="inherit" component={NavLink} to="/portal/knowledge">Knowledge</Button>
          <Button color="inherit" component={NavLink} to="/portal/assistant" startIcon={<SmartToyIcon />}>Assistant</Button>
          <Box sx={{ flexGrow: 1 }} />
          <NotificationsMenu portal />
          <Typography variant="body2">{user.name}</Typography>
          <Button color="inherit" onClick={() => { clear(); navigate('/login') }}>Logout</Button>
        </Toolbar>
      </AppBar>
      <Container maxWidth="lg" sx={{ py: 4 }}>
        <Outlet />
      </Container>
    </Box>
  )
}
