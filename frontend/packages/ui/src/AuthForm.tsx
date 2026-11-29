"use client";

import { useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import { Button, Card, Notification, StatusPill, TextInput } from "./index";
import { useSession } from "./SessionProvider";

export function AuthForm({
  redirectTo = "/account",
  customerRedirectTo,
}: {
  redirectTo?: string;
  customerRedirectTo?: string;
}) {
  const router = useRouter();
  const { user, login, logout: signOut } = useSession();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [logoutBusy, setLogoutBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const signedInUser = await login(email, password);
      router.replace(customerRedirectTo && !signedInUser.roles.includes("seller") ? customerRedirectTo : redirectTo);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to reach the authentication service.");
    } finally {
      setBusy(false);
    }
  }

  async function logout() {
    setLogoutBusy(true);
    setError("");
    try {
      await signOut();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to reach the authentication service.");
    } finally {
      setLogoutBusy(false);
    }
  }

  return (
    <Card className="auth-card">
      {user ? (
        <div className="auth-success">
          <span className="auth-success__mark" aria-hidden="true">
            ✓
          </span>
          <StatusPill tone="success">Session Active</StatusPill>
          <h1 style={{ marginTop: 12 }}>Signed in</h1>
          <p>
            Signed in as <strong>{user.email}</strong>. Tokens remain in this page&apos;s memory and are not written to browser storage.
          </p>
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <div style={{ display: "flex", gap: 10, marginTop: 12 }}>
            <Button onClick={() => router.replace(redirectTo)}>Continue</Button>
            <Button variant="secondary" disabled={logoutBusy} onClick={logout}>
              {logoutBusy ? "Signing out…" : "Sign out"}
            </Button>
          </div>
        </div>
      ) : (
        <form onSubmit={submit} className="auth-form">
          <p className="eyebrow">SHOPLEX Identity</p>
          <h1>Welcome back</h1>
          <p className="auth-intro">Sign in with your verified SHOPLEX account to access your portal.</p>

          <TextInput
            label="Email address"
            type="email"
            autoComplete="email"
            placeholder="name@company.com"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />

          <div className="auth-password-wrap">
            <TextInput
              label="Password"
              type={showPassword ? "text" : "password"}
              autoComplete="current-password"
              placeholder="Enter your password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
            <button
              type="button"
              className="auth-password-toggle"
              onClick={() => setShowPassword((prev) => !prev)}
              aria-label={showPassword ? "Hide password" : "Show password"}
            >
              {showPassword ? "Hide" : "Show"}
            </button>
          </div>

          {error && (
            <Notification title="Authentication failed" tone="danger">
              {error}
            </Notification>
          )}

          <Button type="submit" size="lg" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </Button>

          <div
            style={{
              marginTop: 14,
              padding: "14px 16px",
              borderRadius: "var(--radius-sm, 10px)",
              border: "1px solid var(--line, #e2e8f0)",
              background: "var(--ivory, #faf9f6)",
              fontSize: 12,
              display: "grid",
              gap: 8,
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <strong style={{ fontSize: 12, color: "var(--ink, #0f172a)" }}>
                Quick Demo Login (Click any account to auto-fill)
              </strong>
              <code style={{ fontSize: 11, color: "var(--slate, #64748b)" }}>Pass: Shoplex-Demo-2026!</code>
            </div>
            <div style={{ display: "grid", gap: 6 }}>
              {[
                { role: "Owner (:3004)", email: "owner@shoplex.local" },
                { role: "Admin (:3002)", email: "admin@shoplex.local" },
                { role: "Manager (:3003)", email: "manager@shoplex.local" },
                { role: "Seller (:3001)", email: "seller@shoplex.local" },
                { role: "Customer (:3000)", email: "customer@shoplex.local" },
              ].map((acc) => (
                <button
                  key={acc.email}
                  type="button"
                  onClick={() => {
                    setEmail(acc.email);
                    setPassword("Shoplex-Demo-2026!");
                    setError("");
                  }}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    padding: "7px 10px",
                    borderRadius: 6,
                    border: "1px solid var(--line, #e2e8f0)",
                    background: email === acc.email ? "#eff6ff" : "#ffffff",
                    cursor: "pointer",
                    textAlign: "left",
                    fontSize: 12,
                  }}
                >
                  <span>
                    <strong>{acc.role}:</strong> <code>{acc.email}</code>
                  </span>
                  <span style={{ color: "var(--cobalt, #2563eb)", fontWeight: 600, fontSize: 11 }}>
                    Fill ↗
                  </span>
                </button>
              ))}
            </div>
            <div style={{ fontSize: 11, color: "var(--slate, #64748b)" }}>
              All accounts password: <strong><code>Shoplex-Demo-2026!</code></strong>
            </div>
          </div>

          <div className="auth-links">
            <a href="/password-reset">Forgot password?</a>
            <a href="/verify-email">Verify email</a>
          </div>
          <p className="auth-note">
            Protected by Argon2 hashing, JWT refresh-token rotation, and server-side RBAC.
          </p>
        </form>
      )}
    </Card>
  );
}
