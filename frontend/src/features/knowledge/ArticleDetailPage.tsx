import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import ReactMarkdown from 'react-markdown'
import { Alert, Box, Button, Card, CardContent, CircularProgress, TextField, Typography } from '@mui/material'
import { errorMessage, getOne, patch, post } from '../../api/client'
import { StatusChip } from '../../components/StatusChip'
import { isAgent, useAuth } from '../../store/auth'

export default function ArticleDetailPage() {
  const { id = '' } = useParams()
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [body, setBody] = useState<string | null>(null)
  const [title, setTitle] = useState<string | null>(null)
  const [error, setError] = useState('')
  const { data: article, isLoading } = useQuery({ queryKey: ['article', id], queryFn: () => getOne(`/kb/${id}`) })
  const save = useMutation({
    mutationFn: () => patch(`/kb/${id}`, { title: title ?? article.title, body: body ?? article.body, category: article.category, tags: article.tags || [], status: article.status }),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['article', id] }); setEditing(false) },
    onError: (err) => setError(errorMessage(err))
  })
  const helpful = useMutation({ mutationFn: () => post(`/kb/${id}/helpful`), onSuccess: () => queryClient.invalidateQueries({ queryKey: ['article', id] }) })
  if (isLoading) return <CircularProgress />
  if (!article) return <Alert severity="error">Article not found.</Alert>
  return (
    <Card><CardContent sx={{ display: 'grid', gap: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <Typography variant="h5" sx={{ flexGrow: 1 }}>{title ?? article.title}</Typography>
        <StatusChip value={article.status} />
        <Button onClick={() => helpful.mutate()}>Helpful ({article.helpful_count || 0})</Button>
        {isAgent(user) && <Button variant="contained" onClick={() => editing ? save.mutate() : setEditing(true)}>{editing ? 'Save' : 'Edit'}</Button>}
      </Box>
      {error && <Alert severity="error">{error}</Alert>}
      <Typography color="text.secondary">{article.category} · {article.views || 0} views</Typography>
      {editing ? (
        <>
          <TextField label="Title" value={title ?? article.title} onChange={(e) => setTitle(e.target.value)} />
          <TextField label="Markdown body" value={body ?? article.body} onChange={(e) => setBody(e.target.value)} multiline minRows={14} fullWidth />
        </>
      ) : (
        <Box className="markdown"><ReactMarkdown>{article.body}</ReactMarkdown></Box>
      )}
    </CardContent></Card>
  )
}
