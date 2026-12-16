"use client"

import type { ApiInit } from "./api-server"
import { ApiError } from "./errors"
import { leaveFor } from "./leave-for"
import { signInAddress } from "./safe-next"

/** Call the backend from the browser, through the proxy that holds the session. */
export async function api<T>(path: string, init: ApiInit = {}): Promise<T> {
  const response = await fetch(`/api/proxy${path}`, {
    method: init.method ?? "GET",
    headers: init.body === undefined ? undefined : { "Content-Type": "application/json" },
    body: init.body === undefined ? undefined : JSON.stringify(init.body),
  })
  if (response.status === 401) {
    leaveFor(signInAddress(window.location.pathname + window.location.search))
    // Nothing more to say on a page that is going away.
    return new Promise<never>(() => {})
  }
  const body: unknown = response.status === 204 ? undefined : await response.json().catch(() => null)
  if (!response.ok) throw new ApiError(response.status, body)
  return body as T
}

/** The reason to show a person when a request fails. */
export function reasonOf(error: unknown): string {
  return error instanceof ApiError ? error.message : "The server didn't answer. Check your connection and try again."
}
