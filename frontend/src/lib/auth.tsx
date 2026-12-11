import React, { createContext, useContext, useEffect, useState } from "react";
import { api, Me, Role } from "./api";
import { disconnectWs } from "./ws";

interface AuthCtx {
  me: Me | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<Me>;
  loginWithGoogle: (idToken: string, role?: "patient" | "family" | "applicant", allowCreate?: boolean) => Promise<Me>;
  linkGoogleAccount: (idToken: string) => Promise<Me>;
  register: (body: Record<string, unknown>) => Promise<Me>;
  refreshMe: () => Promise<Me | null>;
  logout: () => void;
}

const Ctx = createContext<AuthCtx | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!api.getToken()) {
      setLoading(false);
      return;
    }
    api.get<Me>("/auth/me").then(setMe).catch(() => api.setToken(null)).finally(() => setLoading(false));
  }, []);

  async function login(email: string, password: string) {
    const res = await api.post<{ access_token: string; user: Me }>("/auth/login", { email, password });
    api.setToken(res.access_token);
    setMe(res.user);
    return res.user;
  }

  async function loginWithGoogle(
    idToken: string,
    role: "patient" | "family" | "applicant" = "family",
    allowCreate = true
  ) {
    const res = await api.post<{ access_token: string; user: Me }>("/auth/google", {
      id_token: idToken,
      role,
      allow_create: allowCreate,
    });
    api.setToken(res.access_token);
    setMe(res.user);
    return res.user;
  }

  async function linkGoogleAccount(idToken: string) {
    const updated = await api.post<Me>("/auth/link-google", { id_token: idToken });
    setMe(updated);
    return updated;
  }

  async function register(body: Record<string, unknown>) {
    const res = await api.post<{ access_token: string; user: Me }>("/auth/register", body);
    api.setToken(res.access_token);
    setMe(res.user);
    return res.user;
  }

  async function refreshMe(): Promise<Me | null> {
    if (!api.getToken()) return null;
    try {
      const updated = await api.get<Me>("/auth/me");
      setMe(updated);
      return updated;
    } catch {
      return null;
    }
  }

  function logout() {
    disconnectWs();
    api.setToken(null);
    setMe(null);
  }

  return <Ctx.Provider value={{ me, loading, login, loginWithGoogle, linkGoogleAccount, register, refreshMe, logout }}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth must be used within AuthProvider");
  return c;
}

export const ROLE_HOME: Record<Role, string> = {
  patient: "/patient",
  doctor: "/doctor",
  hospital: "/hospital",
  family: "/family",
  applicant: "/hospital/apply",
  admin: "/admin",
};
