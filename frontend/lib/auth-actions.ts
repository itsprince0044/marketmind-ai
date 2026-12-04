"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { api, SESSION_COOKIE, type User } from "@/lib/api";

export type AuthState = { error?: string; email: string; name?: string; needCode?: boolean } | null;

type Login = { token: string; expires_at: string; user: User } | { code_required: true; challenge: string };

// Between the password and the code, only this short-lived challenge is kept (never the password).
const CHALLENGE_COOKIE = "mm_challenge";
const json = (body: object) => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

/** null = signed in; "code" = password right, authenticator code needed next; otherwise the error. */
async function startSession(path: string, body: object): Promise<string | null> {
  const res = await api<Login>(path, json(body));
  if (!res.ok) return res.error;
  const jar = await cookies();
  if ("code_required" in res.data) {
    jar.set(CHALLENGE_COOKIE, res.data.challenge, {
      httpOnly: true, secure: process.env.NODE_ENV === "production", sameSite: "strict", path: "/", maxAge: 300,
    });
    return "code";
  }
  jar.delete(CHALLENGE_COOKIE);
  jar.set(SESSION_COOKIE, res.data.token, {
    httpOnly: true, // page scripts can't read it
    secure: process.env.NODE_ENV === "production", // https only once deployed; local dev runs on http
    sameSite: "lax",
    path: "/",
    expires: new Date(res.data.expires_at),
  });
  return null;
}

/** Both sign-in steps: email + password, then (for accounts with an authenticator) the 6-digit code. */
export async function signIn(_prev: AuthState, form: FormData): Promise<AuthState> {
  const email = String(form.get("email") ?? "").trim();
  if (form.has("code")) {
    const challenge = (await cookies()).get(CHALLENGE_COOKIE)?.value;
    if (!challenge) return { email, error: "That sign-in expired. Enter your email and password again." };
    const error = await startSession("/api/v1/auth/login/code", { challenge, code: String(form.get("code")) });
    // a wrong code can be retried; an expired challenge or lockout goes back to the password step
    if (error) return { email, error, needCode: !error.startsWith("That sign-in expired") && !error.startsWith("Too many") };
    redirect("/");
  }
  const error = await startSession("/api/v1/auth/login", { email, password: String(form.get("password") ?? "") });
  if (error === "code") return { email, needCode: true };
  if (error) return { error, email };
  redirect("/");
}

export async function signUp(_prev: AuthState, form: FormData): Promise<AuthState> {
  const email = String(form.get("email") ?? "").trim();
  const name = String(form.get("name") ?? "").trim();
  const password = String(form.get("password") ?? "");
  const res = await api<User>("/api/v1/auth/register", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password, name }),
  });
  if (!res.ok) return { error: res.error, email, name };
  const error = await startSession("/api/v1/auth/login", { email, password });
  if (error) return { error, email, name };
  redirect("/");
}

export async function signOut(): Promise<void> {
  await api("/api/v1/auth/logout", { method: "POST" }); // ends the session on the server too, not just here
  (await cookies()).delete(SESSION_COOKIE);
  redirect("/welcome");
}
