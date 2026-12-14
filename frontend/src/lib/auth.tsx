import { createContext, useCallback, useContext, useEffect, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, UNAUTHORIZED_EVENT, api } from "../api/client";

export type Role = "viewer" | "analyst" | "admin";
const RANK: Record<Role, number> = { viewer: 0, analyst: 1, admin: 2 };

export interface User {
  id: number;
  email: string;
  display_name: string | null;
  role: Role;
  password_change_required: boolean;
}

export function roleAtLeast(role: Role | undefined, needed: Role): boolean {
  return role !== undefined && RANK[role] >= RANK[needed];
}

interface AuthState {
  user: User | null;
  loading: boolean;
  /** True when the API could not be reached at all (not the same as "signed out"). */
  unreachable: boolean;
  login: (email: string, password: string) => Promise<User>;
  logout: () => Promise<void>;
  refresh: () => Promise<unknown>;
  can: (role: Role) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);
const ME = ["auth-me"];

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const me = useQuery({
    queryKey: ME,
    queryFn: async () => {
      try {
        return (await api.get<{ user: User }>("/auth/me")).user;
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    retry: false,
    staleTime: 5 * 60_000,
  });

  useEffect(() => {
    // Any 401 from a data request means the session ended: drop cached data and show sign-in.
    const onUnauthorized = () => {
      qc.setQueryData(ME, null);
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== ME[0] });
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [qc]);

  const login = useCallback(async (email: string, password: string) => {
    const res = await api.post<{ user: User }>("/auth/login", { email, password });
    qc.removeQueries({ predicate: (q) => q.queryKey[0] !== ME[0] });
    qc.setQueryData(ME, res.user);
    return res.user;
  }, [qc]);

  const logout = useCallback(async () => {
    try {
      await api.post("/auth/logout", {});
    } finally {
      // Keep the auth-me query itself (its observer must see the change); drop all cached data.
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== ME[0] });
      qc.setQueryData(ME, null);
    }
  }, [qc]);

  const user = me.data ?? null;
  const value: AuthState = {
    user,
    loading: me.isPending,
    unreachable: me.isError,
    login,
    logout,
    refresh: () => me.refetch(),
    can: (role) => roleAtLeast(user?.role, role),
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
