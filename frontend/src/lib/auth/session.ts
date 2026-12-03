import { type QueryClient, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError, api } from '../api/client'
import type { Me } from '../api/types'

export const ME_QUERY_KEY = ['me'] as const

/**
 * Replace the session in place and reset every other query.
 * Do NOT use queryClient.clear(): it detaches mounted observers (e.g. useMe),
 * so the UI would keep showing the previous user/organization.
 * resetQueries refetches anything on screen, so no data from the previous
 * organization stays visible.
 */
function applySession(qc: QueryClient, me: Me | null) {
  qc.setQueryData(ME_QUERY_KEY, me)
  return qc.resetQueries({ predicate: (q) => q.queryKey[0] !== ME_QUERY_KEY[0] })
}

/** Current user, or null when signed out. Other errors propagate. */
export function useMe() {
  return useQuery({
    queryKey: ME_QUERY_KEY,
    queryFn: async (): Promise<Me | null> => {
      try {
        return await api.get<Me>('/users/me')
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) return null
        throw err
      }
    },
    staleTime: 60_000,
    retry: false,
  })
}

/** True if the active role has the permission (or any of them, for an array). */
export function usePermission(permission: string | string[]): boolean {
  const { data } = useMe()
  const granted = data?.active_organization?.permissions ?? []
  const wanted = Array.isArray(permission) ? permission : [permission]
  return wanted.some((p) => granted.includes(p))
}

export function useLogin() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { email: string; password: string }) => api.post<Me>('/auth/login', body),
    onSuccess: (me) => applySession(qc, me),
  })
}

export function useLogout() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.post<{ status: string }>('/auth/logout'),
    // Only on success: if the server did not revoke the session, the UI must not claim it did.
    onSuccess: () => applySession(qc, null),
  })
}

export function useSwitchOrganization() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (organizationId: string) =>
      api.post<Me>('/auth/switch-organization', { organization_id: organizationId }),
    onSuccess: (me) => applySession(qc, me),
  })
}

/** Apply a new session/organization returned by the server (accept invite, new org). */
export function useApplySession() {
  const qc = useQueryClient()
  return (me: Me | null) => applySession(qc, me)
}
