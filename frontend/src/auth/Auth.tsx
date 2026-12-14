/** Single-owner sign-in. Accounts are created on the server (`python -m app.cli create-owner`), never here. */
import { useEffect, useState, type ReactNode } from "react";
import { Navigate, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LogIn, LogOut, ShieldCheck } from "lucide-react";
import { api, ApiError, UNAUTHORIZED_EVENT } from "../api/client";
import { ErrorCallout, Loading } from "../components/ui";

export interface Me { id: string; username: string; display_name: string; role: string }
export const ME_KEY = ["auth", "me"] as const;

export function useMe() {
  return useQuery({ queryKey: ME_KEY, queryFn: () => api<Me>("/api/auth/me"), retry: false, staleTime: 60_000 });
}

/** Renders children only for a signed-in owner; anything else goes to /login (and comes back after). */
export function RequireAuth({ children }: { children: ReactNode }) {
  const me = useMe();
  const qc = useQueryClient();
  const loc = useLocation();
  const nav = useNavigate();
  useEffect(() => {
    const onUnauthorized = () => {
      qc.removeQueries({ queryKey: ME_KEY });
      nav(`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`, { replace: true });
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [qc, nav, loc.pathname, loc.search]);
  if (me.isLoading) return <div className="login-wrap"><Loading what="Checking your session" /></div>;
  if (me.error instanceof ApiError && me.error.status === 401) {
    return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />;
  }
  if (me.error) return <div className="login-wrap"><ErrorCallout error={me.error} title="Could not reach the server" /></div>;
  return <>{children}</>;
}

export function SignOut({ compact }: { compact?: boolean }) {
  const me = useMe();
  const qc = useQueryClient();
  const nav = useNavigate();
  const out = useMutation({
    mutationFn: () => api("/api/auth/logout", { method: "POST" }),
    onSettled: () => { qc.clear(); nav("/login", { replace: true }); },
  });
  if (!me.data) return null;
  if (compact) {
    return (
      <button className="btn ghost sm" onClick={() => out.mutate()} disabled={out.isPending}
        aria-label={`Sign out (signed in as ${me.data.display_name})`} title={`Signed in as ${me.data.display_name} · Sign out`}>
        <LogOut size={15} aria-hidden />
      </button>
    );
  }
  return (
    <div className="row" style={{ gap: 6 }}>
      <span className="faint" style={{ fontSize: 12 }} title={`Signed in as ${me.data.username} (owner)`}>
        <ShieldCheck size={13} aria-hidden style={{ verticalAlign: "-2px" }} /> {me.data.display_name}</span>
      <button className="btn ghost sm" onClick={() => out.mutate()} disabled={out.isPending}><LogOut size={14} aria-hidden /> Sign out</button>
    </div>
  );
}

export function Login() {
  const [params] = useSearchParams();
  const next = params.get("next") || "/";
  const qc = useQueryClient();
  const nav = useNavigate();
  const status = useQuery({ queryKey: ["auth", "status"], queryFn: () => api<{ owner_exists: boolean }>("/api/auth/status") });
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const login = useMutation({
    mutationFn: () => api<Me>("/api/auth/login", { body: { username, password } }),
    onSuccess: (me) => { setPassword(""); qc.setQueryData(ME_KEY, me); nav(next.startsWith("/") && !next.startsWith("//") ? next : "/", { replace: true }); },
    onError: () => setPassword(""),
  });
  return (
    <main className="login-wrap">
      <form className="panel stack login" onSubmit={(e) => { e.preventDefault(); if (username && password) login.mutate(); }} aria-labelledby="login-h">
        <div className="row"><span className="logo" aria-hidden>CP</span><div><div className="eyebrow">Co-PM</div><h1 id="login-h" style={{ fontSize: 20 }}>Sign in</h1></div></div>
        <p className="muted" style={{ fontSize: 13 }}>One owner account. Every YES, rejection, gate pass and budget change is recorded under it with the time.</p>
        {status.data && !status.data.owner_exists && (
          <div className="callout amber"><div className="title"><span>No owner account yet</span></div>
            <p style={{ marginTop: 4, fontSize: 13 }}>Create it on the server, then sign in here:</p>
            <pre className="json" style={{ marginTop: 6 }}>python -m app.cli create-owner --username &lt;name&gt;</pre></div>
        )}
        <label className="field"><span>Username</span>
          <input className="input" autoComplete="username" autoFocus value={username} onChange={(e) => setUsername(e.target.value)} /></label>
        <label className="field"><span>Password</span>
          <input className="input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        <button className="btn primary" disabled={!username || !password || login.isPending}><LogIn size={16} aria-hidden /> {login.isPending ? "Signing in…" : "Sign in"}</button>
        <ErrorCallout error={login.error} />
      </form>
    </main>
  );
}
