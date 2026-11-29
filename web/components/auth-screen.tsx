"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { z } from "zod";
import { Button } from "./button";
import { api, json } from "@/lib/api";
import { clearPreviousWorkspaceKey, localMode, previousWorkspaceKey, saveAuthDestination, supabase, takeAuthDestination, type LocalAccount } from "@/lib/auth";

type Mode = "signin" | "signup" | "magic" | "recover" | "reset";
const email = z.email("Enter a valid email address.");
const password = z.string().min(10, "Use at least 10 characters for your new password.").max(128);

export function AuthScreen({ view, next, onDone }: {
  view: string; next: string; onDone: (destination: string, account?: LocalAccount) => void;
}) {
  const [mode, setMode] = useState<Mode>(view === "reset" ? "reset" : next === "upload" ? "signup" : "signin");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [passwordVisible, setPasswordVisible] = useState(false);
  const callbackStarted = useRef(false);

  useEffect(() => {
    if (!supabase || (view !== "auth" && view !== "reset") || callbackStarted.current) return;
    callbackStarted.current = true;
    const client = supabase;
    const finish = async () => {
      const url = new URL(window.location.href);
      const code = url.searchParams.get("code");
      const token = url.searchParams.get("token_hash");
      const type = url.searchParams.get("type");
      const fragment = new URLSearchParams(url.hash.slice(1));
      if (["error", "error_code", "error_description"].some((name) => url.searchParams.has(name) || fragment.has(name))) {
        window.history.replaceState(window.history.state, "", url.pathname);
        setError("Sign-in could not be completed. Please try again.");
        return;
      }
      const session = await client.auth.getSession();
      if (token && (type === "email" || type === "recovery" || type === "signup" || type === "magiclink")) {
        const response = await client.auth.verifyOtp({ token_hash: token, type });
        if (response.error) { setError(response.error.message); return; }
      } else if (!session.data.session && code) {
        const response = await client.auth.exchangeCodeForSession(code);
        if (response.error) { setError(response.error.message); return; }
      }
      if (view === "reset" || type === "recovery") {
        window.history.replaceState(null, "", "/reset");
        setMode("reset");
      } else if ((await client.auth.getSession()).data.session) {
        onDone(takeAuthDestination());
      }
    };
    void finish();
  }, [view, onDone]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!supabase && !localMode) return;
    setError("");
    setMessage("");
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      const address = mode === "reset" ? "" : email.parse(form.get("email"));
      const secret = String(form.get("password") || "");
      if (!supabase) {
        if (mode !== "signin" && mode !== "signup") return;
        const oldKey = mode === "signup" ? previousWorkspaceKey() : null;
        const options = json("POST", { email: address, password: mode === "signup" ? password.parse(secret) : secret });
        const headers = new Headers(options.headers);
        if (oldKey) headers.set("Authorization", `Bearer ${oldKey}`);
        const result = await api<{ account: LocalAccount }>(`/auth/${mode}`, { ...options, headers });
        if (oldKey) clearPreviousWorkspaceKey();
        onDone(next, result.account);
        return;
      }
      const redirectTo = `${window.location.origin}/auth/callback`;
      if (mode === "signin") {
        const result = await supabase.auth.signInWithPassword({ email: address, password: secret });
        if (result.error) throw result.error;
        onDone(next);
      } else if (mode === "signup") {
        saveAuthDestination(next);
        const result = await supabase.auth.signUp({
          email: address, password: password.parse(secret), options: { emailRedirectTo: redirectTo },
        });
        if (result.error) throw result.error;
        if (result.data.session) onDone(takeAuthDestination());
        else setMessage("Check your email to verify your account.");
      } else if (mode === "magic") {
        saveAuthDestination(next);
        const result = await supabase.auth.signInWithOtp({
          email: address, options: { emailRedirectTo: redirectTo, shouldCreateUser: true },
        });
        if (result.error) throw result.error;
        setMessage("Check your email for your sign-in link.");
      } else if (mode === "recover") {
        saveAuthDestination(next);
        const result = await supabase.auth.resetPasswordForEmail(address, { redirectTo: `${window.location.origin}/reset` });
        if (result.error) throw result.error;
        setMessage("If the account exists, you’ll receive a password reset link.");
      } else {
        const result = await supabase.auth.updateUser({ password: password.parse(secret) });
        if (result.error) throw result.error;
        onDone(takeAuthDestination());
      }
    } catch (problem) {
      setError(problem instanceof z.ZodError ? problem.issues[0].message :
        problem instanceof Error ? problem.message : "Sign-in could not be completed.");
    } finally {
      setBusy(false);
    }
  }

  async function oauth(provider: "google" | "azure") {
    if (!supabase) return;
    setBusy(true);
    setError("");
    try {
      saveAuthDestination(next);
      const result = await supabase.auth.signInWithOAuth({
        provider, options: {
          redirectTo: `${window.location.origin}/auth/callback`,
          ...(provider === "azure" ? { scopes: "email" } : {}),
        },
      });
      if (result.error) throw result.error;
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Sign-in could not be completed. Please try again.");
      setBusy(false);
    }
  }

  const titles = {
    signin: "Sign in", signup: "Create your account", magic: "Email sign-in link",
    recover: "Reset your password", reset: "Choose a new password",
  };
  const basic = mode === "signin" || mode === "signup";
  return <div className="auth-spread">
    <section className="paper auth-paper">
      <h1>{titles[mode]}</h1>
      {next === "upload" && basic && <p className="auth-context muted">Continue to your resume analysis.</p>}
      {!supabase && !localMode ? <div className="stack">
        <p className="muted">Account setup is required.</p>
        <Button onClick={() => onDone("home")}>Back to home</Button>
      </div> : <>
        {basic && supabase && <div className="stack oauth-buttons">
          <Button variant="secondary" disabled={busy} onClick={() => void oauth("google")}>Continue with Google</Button>
          {process.env.NEXT_PUBLIC_ENABLE_MICROSOFT === "1" &&
            <Button variant="secondary" disabled={busy} onClick={() => void oauth("azure")}>Continue with Microsoft</Button>}
        </div>}
        <form className="stack" onSubmit={(event) => void submit(event)}>
          {mode !== "reset" && <label className="field">Email address<input name="email" type="email" required autoComplete="email" /></label>}
          {["signin", "signup", "reset"].includes(mode) && <label className="field">
            {mode === "reset" ? "New password" : "Password"}
            <input name="password" type={passwordVisible ? "text" : "password"} required minLength={mode === "signin" ? undefined : 10}
              maxLength={128} autoComplete={mode === "signin" ? "current-password" : "new-password"} />
          </label>}
          {basic && <label className="check password-toggle"><input type="checkbox" checked={passwordVisible}
            onChange={(event) => setPasswordVisible(event.target.checked)} /> Show password</label>}
          {error && <p className="notice error" role="alert">{error}</p>}
          {message && <p className="notice" role="status">{message}</p>}
          <Button type="submit" disabled={busy}>{busy ? "One moment…" : ({
            signin: "Sign in", signup: "Create account", magic: "Send sign-in link", recover: "Send recovery email", reset: "Update password",
          })[mode]}</Button>
        </form>
        {mode !== "reset" && <div className="row auth-links">{(supabase ? (["signin", "signup", "magic", "recover"] as const) : (["signin", "signup"] as const))
          .filter((item) => item !== mode).map((item) => <Button key={item} variant="text" onClick={() => {
            setMode(item); setError(""); setMessage("");
          }}>{({ signin: "Sign in", signup: "Create account", magic: "Use a magic link", recover: "Forgot password?" })[item]}</Button>)}</div>}
        {localMode && basic && <p className="auth-local muted">Local account · Google sign-in requires Supabase setup.</p>}
      </>}
    </section>
    <aside className="auth-aside" aria-hidden="true">
      <div className="auth-sketch" />
    </aside>
  </div>;
}
