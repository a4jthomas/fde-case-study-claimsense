"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { apiCall, COOKIE, type Me } from "@/lib/api";

export async function login(formData: FormData) {
  const key = String(formData.get("key") ?? "").trim();
  if (!key) redirect("/login?error=missing");
  // Validate against the API itself: the console has no user table of its own.
  const r = await apiCall<Me>("GET", "/me", key);
  if (!r.ok) redirect(r.status === 401 ? "/login?error=invalid" : `/login?error=${r.code}`);
  cookies().set(COOKIE, key, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge: 60 * 60 * 8,
  });
  redirect("/");
}

export async function logout() {
  cookies().delete(COOKIE);
  redirect("/login");
}
