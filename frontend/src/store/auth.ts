import { create } from 'zustand'
import { persist } from 'zustand/middleware'

export type User = {
  id: string
  name: string
  email: string
  roles: string[]
  group_ids: string[]
  active: boolean
}

type AuthState = {
  accessToken: string | null
  refreshToken: string | null
  user: User | null
  login: (accessToken: string, refreshToken: string, user: User) => void
  clear: () => void
  hasRole: (roles: string[]) => boolean
}

export const useAuth = create<AuthState>()(
  persist(
    (set, get) => ({
      accessToken: null,
      refreshToken: null,
      user: null,
      login: (accessToken, refreshToken, user) => set({ accessToken, refreshToken, user }),
      clear: () => set({ accessToken: null, refreshToken: null, user: null }),
      hasRole: (roles) => {
        const current = get().user?.roles || []
        return roles.some((role) => current.includes(role))
      }
    }),
    { name: 'supportsphere-auth' }
  )
)

export const isAgent = (user: User | null) => !!user?.roles.some((r) => ['agent', 'manager', 'admin'].includes(r))
export const isManager = (user: User | null) => !!user?.roles.some((r) => ['manager', 'admin'].includes(r))
export const isAdmin = (user: User | null) => !!user?.roles.includes('admin')
