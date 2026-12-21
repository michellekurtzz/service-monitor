import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type PropsWithChildren,
} from "react";
import { loginAccount, registerAccount } from "../services/auth";
import { ApiError, requestJson, type AuthenticatedRequest } from "../services/http";
import type { LoginInput, PublicUser, RegistrationInput } from "../types/auth";

export type AuthStatus = "anonymous" | "authenticated";

type AuthSession = {
  accessToken: string;
  user: PublicUser;
  expiresAt: number;
};

type AuthContextValue = {
  user: PublicUser | null;
  status: AuthStatus;
  login: (input: LoginInput) => Promise<void>;
  register: (input: RegistrationInput) => Promise<PublicUser>;
  logout: () => void;
  requestAuthenticated: AuthenticatedRequest;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: PropsWithChildren) {
  const [session, setSession] = useState<AuthSession | null>(null);

  const logout = useCallback(() => {
    setSession(null);
  }, []);

  useEffect(() => {
    if (!session) return;
    const timeout = window.setTimeout(
      logout,
      Math.max(0, session.expiresAt - Date.now()),
    );
    return () => window.clearTimeout(timeout);
  }, [session, logout]);

  const login = useCallback(async (input: LoginInput) => {
    const result = await loginAccount(input);
    setSession({
      accessToken: result.access_token,
      user: result.user,
      expiresAt: Date.now() + result.expires_in * 1000,
    });
  }, []);

  const register = useCallback((input: RegistrationInput) => registerAccount(input), []);

  const requestAuthenticated = useCallback<AuthenticatedRequest>(
    async <T,>(path: string, method: "GET" | "POST" | "PATCH" | "DELETE", payload?: unknown) => {
      if (!session) throw new ApiError("unauthorized", 401);
      try {
        return await requestJson<T>(path, method, payload, session.accessToken);
      } catch (error) {
        if (error instanceof ApiError && error.code === "unauthorized") logout();
        throw error;
      }
    },
    [session, logout],
  );

  const value = useMemo<AuthContextValue>(() => ({
    user: session?.user ?? null,
    status: session ? "authenticated" : "anonymous",
    login,
    register,
    logout,
    requestAuthenticated,
  }), [session, login, register, logout, requestAuthenticated]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used within AuthProvider.");
  return context;
}
