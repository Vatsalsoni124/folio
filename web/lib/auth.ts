"use client";

import { createBrowserClient } from "@supabase/ssr";

const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
const key = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
export const supabase = url && key ? createBrowserClient(url, key) : null;
export const localMode = !supabase && (
  process.env.NEXT_PUBLIC_FOLIO_LOCAL === "1" || process.env.NODE_ENV === "development"
);

const localKey = "folio.workspace-key";
const nextKey = "folio.after-auth";
export type LocalAccount = { id: string; email: string };

export function previousWorkspaceKey() {
  return localStorage.getItem(localKey);
}

export function clearPreviousWorkspaceKey() {
  localStorage.removeItem(localKey);
}

export function saveAuthDestination(view: string) {
  localStorage.setItem(nextKey, view);
}

export function takeAuthDestination() {
  const view = localStorage.getItem(nextKey) || "home";
  localStorage.removeItem(nextKey);
  return view;
}

export async function signOut() {
  if (supabase) await supabase.auth.signOut();
  else if (localMode) {
    const response = await fetch("/api/auth/signout", { method: "POST", cache: "no-store" });
    if (!response.ok) throw new Error("Could not sign out. Please try again.");
  }
  sessionStorage.removeItem("folio.selected-analysis");
  // Clear the old in-memory workspace and any session-bound application state.
  window.location.assign(new URL("/", window.location.origin));
}
