import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, setCsrfToken } from '../../api/client';
import { authApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { Me, User } from '../../api/types';

/** Current session. `null` = not logged in. The CSRF token is kept in memory only. */
async function fetchMe(): Promise<Me | null> {
  try {
    const me = await authApi.me();
    setCsrfToken(me.csrf_token);
    return me;
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      setCsrfToken(null);
      return null;
    }
    throw error;
  }
}

export function useMe() {
  return useQuery({ queryKey: keys.me, queryFn: fetchMe, staleTime: 5 * 60_000, retry: 1 });
}

/** For screens rendered below the auth guard, where a user is guaranteed. */
export function useCurrentUser(): User {
  const { data } = useMe();
  if (!data) throw new Error('useCurrentUser must be used below RequireAuth');
  return data.user;
}

export function useLogin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ loginId, password }: { loginId: string; password: string }) => authApi.login(loginId, password),
    onSuccess: (me) => {
      setCsrfToken(me.csrf_token);
      queryClient.clear();
      queryClient.setQueryData(keys.me, me);
    },
  });
}

export function useLogout() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => authApi.logout(),
    onSettled: () => {
      setCsrfToken(null);
      queryClient.clear();
      queryClient.setQueryData(keys.me, null);
    },
  });
}
