import type { ApiInit } from "./api-server"
import { UnreachableError } from "./errors"

const TIME_LIMIT_MS = 30_000

/** One call to the real backend. `body` of the answer is null when it isn't JSON. */
export async function callBackend(
  path: string,
  init: ApiInit,
  token?: string,
): Promise<{ status: number; body: unknown }> {
  const base = (process.env.BACKEND_API_BASE_URL || "http://127.0.0.1:8088/api/v1").replace(/\/+$/, "")
  // In production the backend sends plain http to https. Nothing between here and there says
  // that the person did come over https.
  const headers: Record<string, string> = { Accept: "application/json", "X-Forwarded-Proto": "https" }
  if (token) headers.Authorization = `Bearer ${token}`
  if (init.body !== undefined) headers["Content-Type"] = "application/json"
  let response: Response
  let text: string
  try {
    response = await fetch(new URL(base + path), {
      method: init.method ?? "GET",
      headers,
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      cache: "no-store",
      signal: AbortSignal.timeout(TIME_LIMIT_MS),
    })
    text = await response.text()
  } catch (cause) {
    throw new UnreachableError({ cause })
  }
  let body: unknown = null
  try {
    if (text) body = JSON.parse(text)
  } catch {
    // An error page from something in between. The status says enough.
  }
  return { status: response.status, body }
}
