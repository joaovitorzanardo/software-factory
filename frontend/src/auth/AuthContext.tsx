import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { setUnauthorizedHandler, signIn as signInRequest } from "../api/client";

type AuthValue = {
  unauthorized: boolean;
  authEpoch: number;
  signIn(token: string): Promise<"ok" | "invalid" | "error">;
};

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [unauthorized, setUnauthorized] = useState(false);
  const [authEpoch, setAuthEpoch] = useState(0);

  useEffect(() => {
    setUnauthorizedHandler(() => setUnauthorized(true));
    return () => setUnauthorizedHandler(() => {});
  }, []);

  const signIn = useCallback(async (token: string) => {
    const result = await signInRequest(token);
    if (result === "ok") {
      setUnauthorized(false);
      // Quem faz polling põe authEpoch em deps para recarregar após o login.
      setAuthEpoch((n) => n + 1);
    }
    return result;
  }, []);

  const value = useMemo(() => ({ unauthorized, authEpoch, signIn }), [unauthorized, authEpoch, signIn]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth precisa estar dentro de AuthProvider");
  return ctx;
}
