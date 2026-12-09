"use server";

// Sign in and out. The session token lives in an httpOnly cookie, so page scripts can't read it.
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { api, loginEnabled, SESSION_COOKIE } from "@/lib/api";

export async function signIn(formData: FormData): Promise<void> {
  if (!loginEnabled) redirect("/");
  const token = await api.login(String(formData.get("email")), String(formData.get("password")));
  if (!token) redirect("/login?error=1");
  (await cookies()).set(SESSION_COOKIE, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.COOKIE_SECURE === "true",
    path: "/",
    maxAge: 7 * 24 * 3600,
  });
  redirect("/");
}

export async function signOut(): Promise<void> {
  if (!loginEnabled) redirect("/");
  const jar = await cookies();
  const token = jar.get(SESSION_COOKIE)?.value;
  if (token) await api.logout(token);
  jar.delete(SESSION_COOKIE);
  redirect("/login");
}
