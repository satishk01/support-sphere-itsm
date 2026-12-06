import axios from 'axios'
import { useAuth } from '../store/auth'

export type ListResponse<T = any> = {
  items: T[]
  total: number
  page: number
  page_size: number
}

export const api = axios.create({ baseURL: '/api/v1', timeout: 20000 })

api.interceptors.request.use((config) => {
  const token = useAuth.getState().accessToken
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const original = error.config as any
    const auth = useAuth.getState()
    const canRefresh = error.response?.status === 401 && auth.refreshToken && original && !original._retry && !['/auth/login', '/auth/refresh'].includes(original.url)
    if (canRefresh) {
      original._retry = true
      try {
        const refreshed = (await axios.post('/api/v1/auth/refresh', { refresh_token: auth.refreshToken })).data
        useAuth.getState().login(refreshed.access_token, refreshed.refresh_token, refreshed.user)
        original.headers = original.headers || {}
        original.headers.Authorization = `Bearer ${refreshed.access_token}`
        return api(original)
      } catch {
        useAuth.getState().clear()
      }
    } else if (error.response?.status === 401) {
      useAuth.getState().clear()
    }
    return Promise.reject(error)
  }
)

export async function getList<T = any>(path: string, params: Record<string, any> = {}): Promise<ListResponse<T>> {
  const clean = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''))
  return (await api.get(path, { params: clean })).data
}

export async function getOne<T = any>(path: string): Promise<T> {
  return (await api.get(path)).data
}

export async function post<T = any>(path: string, body: any = {}): Promise<T> {
  return (await api.post(path, body)).data
}

export async function patch<T = any>(path: string, body: any): Promise<T> {
  return (await api.patch(path, body)).data
}

export async function del<T = any>(path: string): Promise<T> {
  return (await api.delete(path)).data
}

export function errorMessage(error: any): string {
  return error?.response?.data?.error?.message || error?.message || 'Request failed'
}
