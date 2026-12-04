"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { api, SESSION_COOKIE, type User } from "@/lib/api";

export type AuthState = { error: string; email: string; name?: string } | null;

type Login = { token: string; expires_at: string; user: User };

async function startSession(email: string, password: string): Promise<string | null> {
  const res = await api<Login>("/api/v1/auth/login", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password }),
  });
  if (!res.ok) return res.error;
  (await cookies()).set(SESSION_COOKIE, res.data.token, {
    httpOnly: true, // page scripts can't read it
    secure: process.env.NODE_ENV === "production", // https only once deployed; local dev runs on http
    sameSite: "lax",
    path: "/",
    expires: new Date(res.data.expires_at),
  });
  return null;
}

export async function signIn(_prev: AuthState, form: FormData): Promise<AuthState> {
  const email = String(form.get("email") ?? "").trim();
  const error = await startSession(email, String(form.get("password") ?? ""));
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
  const error = await startSession(email, password);
  if (error) return { error, email, name };
  redirect("/");
}

export async function signOut(): Promise<void> {
  await api("/api/v1/auth/logout", { method: "POST" }); // ends the session on the server too, not just here
  (await cookies()).delete(SESSION_COOKIE);
  redirect("/welcome");
}
