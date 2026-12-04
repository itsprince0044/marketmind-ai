"use client";

import { useActionState, useState } from "react";
import { signIn, signUp, type AuthState } from "@/lib/auth-actions";

const field = "w-full rounded-md border border-line bg-bg px-3 py-2 text-base placeholder:text-muted focus:border-accent focus:outline-none sm:text-sm";

export function AuthForm() {
  const [mode, setMode] = useState<"in" | "up">("in");
  const [inState, inAction, inPending] = useActionState<AuthState, FormData>(signIn, null);
  const [upState, upAction, upPending] = useActionState<AuthState, FormData>(signUp, null);
  const up = mode === "up";
  const state = up ? upState : inState;
  const pending = up ? upPending : inPending;
  const codeStep = !up && inState?.needCode;

  return (
    <div className="rounded-xl border border-line bg-panel p-5 shadow-[0_1px_0_var(--line),0_12px_40px_-20px_rgba(0,0,0,0.25)] sm:p-6">
      <div className="mb-5 grid grid-cols-2 rounded-md bg-raised p-1 text-sm" role="tablist" aria-label="Account">
        {(["in", "up"] as const).map((m) => (
          <button key={m} type="button" role="tab" aria-selected={mode === m} onClick={() => setMode(m)}
            className={`rounded px-3 py-1.5 transition-colors ${mode === m ? "bg-panel font-medium text-ink shadow-sm" : "text-muted hover:text-ink"}`}>
            {m === "in" ? "Sign in" : "Create account"}
          </button>
        ))}
      </div>

      {codeStep ? (
        <form key="code" action={inAction} className="space-y-3">
          <input type="hidden" name="email" value={inState.email} />
          <p className="text-sm text-muted">
            Step 2 of 2 for <span className="text-ink">{inState.email}</span>: enter the 6-digit code from your authenticator app.
          </p>
          <Field label="Authentication code" htmlFor="code">
            <input id="code" name="code" required autoFocus inputMode="numeric" autoComplete="one-time-code"
              pattern="[0-9 ]{6,7}" maxLength={7} placeholder="123 456" className={`${field} num tracking-widest`} />
          </Field>
          {inState.error && <p role="alert" className="rounded-md border border-down/40 bg-down/10 px-3 py-2 text-sm text-down">{inState.error}</p>}
          <button type="submit" disabled={inPending}
            className="w-full rounded-md bg-accent px-4 py-2.5 font-medium text-on-accent transition hover:opacity-90 disabled:opacity-60">
            {inPending ? "Checking…" : "Verify and sign in"}
          </button>
          <p className="text-center text-xs text-muted">The code changes every 30 seconds. The sign-in expires after 5 minutes.</p>
        </form>
      ) : (
      <form key={mode} action={up ? upAction : inAction} className="space-y-3">
        {up && (
          <Field label="Name" htmlFor="name">
            <input id="name" name="name" required maxLength={100} autoComplete="name" defaultValue={state?.name} className={field} />
          </Field>
        )}
        <Field label="Email" htmlFor="email">
          <input id="email" name="email" type="email" required maxLength={254} autoComplete="email" defaultValue={state?.email}
            className={field} placeholder="you@example.com" />
        </Field>
        <Field label="Password" htmlFor="password" hint={up ? "At least 10 characters." : undefined}>
          <input id="password" name="password" type="password" required minLength={up ? 10 : 1} maxLength={200}
            autoComplete={up ? "new-password" : "current-password"} className={field} />
        </Field>
        {state?.error && <p role="alert" className="rounded-md border border-down/40 bg-down/10 px-3 py-2 text-sm text-down">{state.error}</p>}
        <button type="submit" disabled={pending}
          className="w-full rounded-md bg-accent px-4 py-2.5 font-medium text-on-accent transition hover:opacity-90 disabled:opacity-60">
          {pending ? "One moment…" : up ? "Create account" : "Sign in"}
        </button>
      </form>
      )}
      <p className="mt-4 text-center text-xs text-muted">
        {up ? "Already have an account? " : "New to MarketMind? "}
        <button type="button" onClick={() => setMode(up ? "in" : "up")} className="font-medium text-accent hover:underline">
          {up ? "Sign in" : "Create a free account"}
        </button>
      </p>
    </div>
  );
}

function Field({ label, htmlFor, hint, children }: { label: string; htmlFor: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1">
      <label htmlFor={htmlFor} className="block text-xs font-medium text-muted">{label}</label>
      {children}
      {hint && <p className="text-xs text-muted">{hint}</p>}
    </div>
  );
}
