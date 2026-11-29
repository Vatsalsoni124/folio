"use client";

import { supabase } from "./auth";

export function json(method: string, data: unknown): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) };
}

async function request(path: string, options?: RequestInit) {
  const session = supabase ? (await supabase.auth.getSession()).data.session : null;
  const token = session?.access_token;
  const headers = new Headers(options?.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`/api${path}`, { ...options, headers, cache: "no-store" });
  if (response.ok) return response;
  const error = await response.json().catch(() => null);
  if (typeof error?.detail === "string") throw new Error(error.detail);
  if (Array.isArray(error?.detail)) {
    const issue = error.detail[0];
    throw new Error(issue?.msg ? String(issue.msg).replace(/^Value error, /, "") : "Check the form and try again.");
  }
  throw new Error("Folio couldn’t complete the request. Try again in a moment.");
}

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await request(path, options);
  return response.status === 204 ? undefined as T : await response.json() as T;
}

export async function download(path: string, filename: string) {
  const response = await request(path);
  const signed = !filename.endsWith(".json") && response.headers.get("Content-Type")?.includes("application/json")
    ? (await response.json() as { signed_url: string }).signed_url : null;
  const object = signed ?? URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = object;
  anchor.download = filename;
  anchor.click();
  if (!signed) window.setTimeout(() => URL.revokeObjectURL(object), 1500);
}

export async function documentPreview(path: string, options?: RequestInit) {
  const response = await request(path, options);
  if (response.headers.get("Content-Type")?.includes("application/json")) {
    const result = await response.json() as { signed_url?: string };
    if (result.signed_url) {
      const url = new URL(result.signed_url);
      url.searchParams.delete("download");
      return { url: url.toString(), revoke: () => {} };
    }
    throw new Error("The document preview is unavailable.");
  }
  const url = URL.createObjectURL(await response.blob());
  return { url, revoke: () => URL.revokeObjectURL(url) };
}
