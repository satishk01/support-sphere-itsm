import { useState } from 'react'
import { Navigate, NavLink, Outlet, useNavigate } from 'react-router-dom'
import {
  AppBar, Box, Divider, Drawer, IconButton, List, ListItemButton, ListItemIcon,
  ListItemText, Menu, MenuItem, TextField, Toolbar, Typography
} from '@mui/material'
import DashboardIcon from '@mui/icons-material/Dashboard'
import ReportProblemIcon from '@mui/icons-material/ReportProblem'
import ShoppingCartIcon from '@mui/icons-material/ShoppingCart'
import AccountTreeIcon from '@mui/icons-material/AccountTree'
import ChangeCircleIcon from '@mui/icons-material/ChangeCircle'
import StorageIcon from '@mui/icons-material/Storage'
import MenuBookIcon from '@mui/icons-material/MenuBook'
import AdminPanelSettingsIcon from '@mui/icons-material/AdminPanelSettings'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import AccountCircleIcon from '@mui/icons-material/AccountCircle'
import TaskAltIcon from '@mui/icons-material/TaskAlt'
import ApprovalIcon from '@mui/icons-material/Approval'
import PlaylistAddCheckIcon from '@mui/icons-material/PlaylistAddCheck'
import CalendarMonthIcon from '@mui/icons-material/CalendarMonth'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import RocketLaunchIcon from '@mui/icons-material/RocketLaunch'
import NotificationImportantIcon from '@mui/icons-material/NotificationImportant'
import AssessmentIcon from '@mui/icons-material/Assessment'
import InsightsIcon from '@mui/icons-material/Insights'
import NotificationsMenu from '../components/NotificationsMenu'
import CopilotDrawer from '../features/copilot/CopilotDrawer'
import { post } from '../api/client'
import { isAdmin, isAgent, useAuth } from '../store/auth'

const drawerWidth = 245

const nav = [
  { label: 'Dashboard', path: '/', icon: <DashboardIcon /> },
  { label: 'Incidents', path: '/incidents', icon: <ReportProblemIcon /> },
  { label: 'Requests', path: '/requests', icon: <ShoppingCartIcon /> },
  { label: 'Requested items', path: '/requested-items', icon: <PlaylistAddCheckIcon /> },
  { label: 'Tasks', path: '/tasks', icon: <TaskAltIcon /> },
  { label: 'Approvals', path: '/approvals', icon: <ApprovalIcon /> },
  { label: 'Problems', path: '/problems', icon: <AccountTreeIcon /> },
  { label: 'Changes', path: '/changes', icon: <ChangeCircleIcon /> },
  { label: 'Change schedule', path: '/changes/calendar', icon: <CalendarMonthIcon /> },
  { label: 'Improvements', path: '/improvements', icon: <TrendingUpIcon /> },
  { label: 'Releases', path: '/releases', icon: <RocketLaunchIcon /> },
  { label: 'Alerts', path: '/alerts', icon: <NotificationImportantIcon /> },
  { label: 'Reports', path: '/reports', icon: <AssessmentIcon /> },
  { label: 'AI insights', path: '/ai-insights', icon: <InsightsIcon /> },
  { label: 'CMDB', path: '/cmdb', icon: <StorageIcon /> },
  { label: 'Knowledge', path: '/knowledge', icon: <MenuBookIcon /> }
]

export default function AppShell() {
  const { user, clear } = useAuth()
  const navigate = useNavigate()
  const [anchor, setAnchor] = useState<null | HTMLElement>(null)
  const [search, setSearch] = useState('')
  if (!user) return <Navigate to="/login" replace />
  if (!isAgent(user)) return <Navigate to="/portal" replace />

  const runSearch = async () => {
    const term = search.trim()
    if (!term) return
    const params = new URLSearchParams()
    try {
      const result = await post('/ai/query', { text: term, resource: 'incidents' })
      const filters = result.query_spec?.filters || {}
      for (const [key, value] of Object.entries(filters)) {
        if (key === 'assignee_id' && value === '__null__') params.set('unassigned', 'true')
        else if (value !== null && value !== undefined) params.set(key, String(value))
      }
      if (result.query_spec?.q) params.set('q', result.query_spec.q)
    } catch {
    }
    if (!params.toString()) params.set('q', term)
    navigate(`/incidents?${params.toString()}`)
  }

  return (
    <Box sx={{ display: 'flex', minHeight: '100vh' }}>
      <AppBar position="fixed" sx={{ zIndex: (theme) => theme.zIndex.drawer + 1 }} elevation={1}>
        <Toolbar sx={{ gap: 2 }}>
          <Typography variant="h6" sx={{ minWidth: 170 }}>SupportSphere</Typography>
          <TextField
            size="small"
            placeholder="Global search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') runSearch() }}
            sx={{ bgcolor: 'white', borderRadius: 1, width: 330 }}
          />
          <Box sx={{ flexGrow: 1 }} />
          <IconButton color="inherit" onClick={() => navigate('/portal/assistant')}><SmartToyIcon /></IconButton>
          <NotificationsMenu />
          <IconButton color="inherit" onClick={(e) => setAnchor(e.currentTarget)}><AccountCircleIcon /></IconButton>
          <Menu anchorEl={anchor} open={!!anchor} onClose={() => setAnchor(null)}>
            <MenuItem disabled>{user.name} ({user.roles.join(', ')})</MenuItem>
            <MenuItem onClick={() => navigate('/portal')}>Open portal</MenuItem>
            <MenuItem onClick={() => { clear(); navigate('/login') }}>Logout</MenuItem>
          </Menu>
        </Toolbar>
      </AppBar>
      <Drawer variant="permanent" sx={{ width: drawerWidth, flexShrink: 0, '& .MuiDrawer-paper': { width: drawerWidth, boxSizing: 'border-box' } }}>
        <Toolbar />
        <Box sx={{ overflow: 'auto' }}>
          <List>
            {nav.map((item) => (
              <ListItemButton key={item.path} component={NavLink} to={item.path} end={item.path === '/'}>
                <ListItemIcon>{item.icon}</ListItemIcon><ListItemText primary={item.label} />
              </ListItemButton>
            ))}
          </List>
          {isAdmin(user) && (
            <>
              <Divider />
              <List>
                <ListItemButton component={NavLink} to="/admin">
                  <ListItemIcon><AdminPanelSettingsIcon /></ListItemIcon><ListItemText primary="Admin" />
                </ListItemButton>
              </List>
            </>
          )}
        </Box>
      </Drawer>
      <Box component="main" sx={{ flexGrow: 1, p: 3, minWidth: 0 }}>
        <Toolbar />
        <Outlet />
      </Box>
      <CopilotDrawer />
    </Box>
  )
}
