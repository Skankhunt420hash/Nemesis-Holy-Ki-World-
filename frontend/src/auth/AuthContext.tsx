import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setUnauthorizedHandler, tokenStore } from "../api/client";
import type { User } from "../api/types";

interface AuthState {
  user: User | null;
  permissions: string[];
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  can: (permission: string) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [permissions, setPermissions] = useState<string[]>([]);
  const [loading, setLoading] = useState<boolean>(() => tokenStore.get() !== null);

  const reset = useCallback(() => {
    setUser(null);
    setPermissions([]);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(reset);
    if (!tokenStore.get()) return () => setUnauthorizedHandler(null);
    api
      .me()
      .then((me) => {
        setUser(me.user);
        setPermissions(me.permissions);
      })
      .catch(() => {
        tokenStore.clear();
        reset();
      })
      .finally(() => setLoading(false));
    return () => setUnauthorizedHandler(null);
  }, [reset]);

  const login = useCallback(async (username: string, password: string) => {
    const res = await api.login(username, password);
    tokenStore.set(res.access_token);
    setUser(res.user);
    setPermissions(res.permissions);
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      tokenStore.clear();
      reset();
    }
  }, [reset]);

  const value = useMemo<AuthState>(
    () => ({ user, permissions, loading, login, logout, can: (p) => permissions.includes(p) }),
    [user, permissions, loading, login, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
