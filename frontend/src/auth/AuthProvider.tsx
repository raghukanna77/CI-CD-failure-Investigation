import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { api, fetchCsrfToken, isApiError, setCsrfToken } from "../api/client";
import type { MeResponse } from "../api/types";
import { AuthContext, type AuthStatus } from "./auth-context";

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [me, setMe] = useState<MeResponse | null>(null);

  const clear = useCallback(() => {
    setMe(null);
    setStatus("unauthenticated");
    setCsrfToken(null);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const response = await api.getMe();
      setMe(response);
      setStatus("authenticated");
      await fetchCsrfToken();
    } catch (error) {
      if (isApiError(error) && error.status === 401) {
        clear();
      } else {
        // Network/outage: treat as signed out but keep the reason available
        // through the login screen; never cache stale identity.
        clear();
      }
    }
  }, [clear]);

  useEffect(() => {
    void refresh();
    const onUnauthorized = () => clear();
    window.addEventListener("cifi:unauthorized", onUnauthorized);
    return () => window.removeEventListener("cifi:unauthorized", onUnauthorized);
  }, [refresh, clear]);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      // Even if revocation is unreachable, clear local identity and cookie
      // state best-effort; the server session expires independently.
    } finally {
      clear();
    }
  }, [clear]);

  const value = useMemo(
    () => ({ status, me, loginUrl: api.loginUrl(), refresh, logout }),
    [status, me, refresh, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
