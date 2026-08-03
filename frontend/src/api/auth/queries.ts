import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { authApi } from './client'
import type { AuthEnvelope } from './types'

export const sessionQueryKey = ['auth', 'session']

/**
 * Only genuine auth-state responses (signup/login/logout/verify/...) carry
 * `meta` — a bare validation error (e.g. an invalid verify-email key) does
 * not, so it must not overwrite the shared session cache with a shape
 * `AppHeader` (and everyone else reading the session) doesn't expect.
 */
function cacheIfAuthResponse(queryClient: QueryClient, data: AuthEnvelope) {
  if (data.meta) queryClient.setQueryData(sessionQueryKey, data)
}

export function useSessionQuery() {
  return useQuery({
    queryKey: sessionQueryKey,
    queryFn: () => authApi.session(),
    staleTime: 60_000,
  })
}

export function useSignupMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ email, password }: { email: string; password: string }) => authApi.signup(email, password),
    onSuccess: (data) => cacheIfAuthResponse(queryClient, data),
  })
}

export function useLoginMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ email, password }: { email: string; password: string }) => authApi.login(email, password),
    onSuccess: (data) => cacheIfAuthResponse(queryClient, data),
  })
}

export function useLogoutMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => authApi.logout(),
    onSuccess: (data) => cacheIfAuthResponse(queryClient, data),
  })
}

/**
 * A query, not a mutation — this is the one-shot "verify whatever key is in
 * the URL" action fired from a route param on mount. `useMutation` triggered
 * from a `useEffect` doesn't survive React StrictMode's dev-only double
 * mount (the real request ends up bound to the observer instance that gets
 * torn down, so the surviving one never settles); `useQuery` with a stable
 * key is exactly what TanStack Query dedupes correctly for that case.
 */
export function useVerifyEmailQuery(key: string | undefined) {
  const queryClient = useQueryClient()
  return useQuery({
    queryKey: ['auth', 'verify-email', key],
    queryFn: async () => {
      const data = await authApi.verifyEmail(key as string)
      cacheIfAuthResponse(queryClient, data)
      return data
    },
    enabled: Boolean(key),
    retry: false,
    staleTime: Infinity,
  })
}

export function useResendVerificationEmailMutation() {
  return useMutation({
    mutationFn: () => authApi.resendVerificationEmail(),
  })
}

export function useGoogleLoginMutation(clientId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (idToken: string) => authApi.googleLogin(idToken, clientId),
    onSuccess: (data) => cacheIfAuthResponse(queryClient, data),
  })
}
