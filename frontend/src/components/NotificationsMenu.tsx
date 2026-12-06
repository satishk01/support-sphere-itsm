import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Badge, Box, Button, Divider, IconButton, ListItemText, Menu, MenuItem, Typography } from '@mui/material'
import NotificationsIcon from '@mui/icons-material/Notifications'
import { getList, post } from '../api/client'

type Props = {
  portal?: boolean
}

function notificationPath(notification: any, portal: boolean) {
  if (!notification.record_type || !notification.record_id) return portal ? '/portal/my-requests' : '/'
  if (portal) {
    if (notification.record_type === 'incident') return `/portal/incidents/${notification.record_id}`
    if (notification.record_type === 'request') return `/portal/requests/${notification.record_id}`
    return '/portal/my-requests'
  }
  const resource = { incident: 'incidents', request: 'requests', problem: 'problems', change: 'changes' }[notification.record_type as string]
  return resource ? `/${resource}/${notification.record_id}` : '/'
}

export default function NotificationsMenu({ portal = false }: Props) {
  const [anchor, setAnchor] = useState<null | HTMLElement>(null)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { data } = useQuery({
    queryKey: ['notifications'],
    queryFn: () => getList('/notifications', { page_size: 30 }),
    refetchInterval: 20000
  })
  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['notifications'] })
  const markOne = useMutation({ mutationFn: (id: string) => post(`/notifications/${id}/read`), onSuccess: invalidate })
  const markAll = useMutation({ mutationFn: () => post('/notifications/read-all'), onSuccess: invalidate })
  const items = data?.items || []
  const unread = items.filter((item: any) => !item.read).length

  const openNotification = (notification: any) => {
    if (!notification.read) markOne.mutate(notification.id)
    setAnchor(null)
    navigate(notificationPath(notification, portal))
  }

  return (
    <>
      <IconButton color="inherit" aria-label="Notifications" onClick={(e) => setAnchor(e.currentTarget)}>
        <Badge badgeContent={unread} color="error"><NotificationsIcon /></Badge>
      </IconButton>
      <Menu anchorEl={anchor} open={!!anchor} onClose={() => setAnchor(null)} PaperProps={{ sx: { width: 390, maxWidth: 'calc(100vw - 32px)' } }}>
        <Box sx={{ px: 2, py: 1, display: 'flex', alignItems: 'center', gap: 1 }}>
          <Typography variant="subtitle1" sx={{ flexGrow: 1 }}>Notifications</Typography>
          <Button size="small" disabled={!unread || markAll.isPending} onClick={() => markAll.mutate()}>Mark all read</Button>
        </Box>
        <Divider />
        {items.map((notification: any) => (
          <MenuItem key={notification.id} onClick={() => openNotification(notification)} sx={{ whiteSpace: 'normal', alignItems: 'flex-start', py: 1.5, bgcolor: notification.read ? 'transparent' : 'action.hover' }}>
            <ListItemText
              primary={notification.message}
              secondary={new Date(notification.created_at).toLocaleString()}
              primaryTypographyProps={{ variant: 'body2', fontWeight: notification.read ? 400 : 650 }}
            />
          </MenuItem>
        ))}
        {items.length === 0 && <MenuItem disabled>No notifications yet</MenuItem>}
      </Menu>
    </>
  )
}
