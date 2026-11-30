import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { api, auth, setUnauthorizedHandler, type Me } from "./api";
import { navigate } from "./hooks";

interface Session {
  me: Me | null;
  loading: boolean;
  loggedIn: boolean;
  refreshMe: () => Promise<void>;
  login: (token: string) => Promise<void>;
  logout: () => Promise<void>;
}

const Ctx = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(!!auth.get());

  const refreshMe = useCallback(async () => {
    if (!auth.get()) {
      setMe(null);
      return;
    }
    try {
      setMe(await api<Me>("/me"));
    } catch {
      /* 401 handled globally */
    } finally {
      setLoading(false);
    }
  }, []);

  const logout = useCallback(async () => {
    auth.clear();
    setMe(null);
    await api("/auth/logout", { method: "POST" }).catch(() => undefined); // clears the media cookie
    navigate("/login");
  }, []);

  useEffect(() => {
    // expired/invalid token anywhere -> back to login (keep the user's place out of the URL: nothing sensitive)
    setUnauthorizedHandler(() => {
      auth.clear();
      setMe(null);
      navigate("/login");
    });
    refreshMe();
  }, [refreshMe]);

  const login = useCallback(async (token: string) => {
    auth.set(token);
    await refreshMe();
  }, [refreshMe]);

  const value = useMemo(() => ({ me, loading, loggedIn: !!me, refreshMe, login, logout }), [me, loading, refreshMe, login, logout]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useSession(): Session {
  const s = useContext(Ctx);
  if (!s) throw new Error("useSession outside SessionProvider");
  return s;
}
