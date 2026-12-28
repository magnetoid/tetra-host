"use client"

import type { ApiInit } from "./api-server"
import { ApiError } from "./errors"
import { leaveFor } from "./leave-for"
import { signInAddress } from "./safe-next"

/** Never settles: there is nothing more to say on a page that is going away. */
function goSignIn(): Promise<never> {
  leaveFor(signInAddress(window.location.pathname + window.location.search))
  return new Promise<never>(() => {})
}

/**
 * Call the backend from the browser, through the proxy that holds the session. With `keepalive` it still arrives when the
 * page is left meanwhile, for up to 64 KB.
 */
export async function api<T>(path: string, init: ApiInit & { keepalive?: boolean; cache?: RequestCache } = {}): Promise<T> {
  const response = await fetch(`/api/proxy${path}`, {
    method: init.method ?? "GET",
    headers: init.body === undefined ? undefined : { "Content-Type": "application/json" },
    body: init.body === undefined ? undefined : JSON.stringify(init.body),
    keepalive: init.keepalive,
    ...(init.cache && { cache: init.cache }),
  })
  if (response.status === 401) return goSignIn()
  const body: unknown = response.status === 204 ? undefined : await response.json().catch(() => null)
  if (!response.ok) throw new ApiError(response.status, body)
  return body as T
}

/** Save what an address of this app answers as a file. Fails like `api`, where a link would show the raw answer. */
export async function download(address: string, name: string): Promise<void> {
  const response = await fetch(address)
  if (response.status === 401) return goSignIn()
  if (!response.ok) throw new ApiError(response.status, await response.json().catch(() => null))
  const link = document.createElement("a")
  link.href = URL.createObjectURL(await response.blob())
  link.download = name
  link.click()
  // Later, because some browsers read the file after the click.
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000)
}

/** Nobody answered, or not in time. What was asked for may be going on all the same. */
export function isUnanswered(error: unknown): boolean {
  if (!(error instanceof ApiError)) return true
  return error.status === 504 || (error.body as { code?: unknown } | null)?.code === "no_answer"
}

/** The reason to show a person when a request fails. */
export function reasonOf(error: unknown): string {
  return error instanceof ApiError ? error.message : "The server didn't answer. Check your connection and try again."
}
