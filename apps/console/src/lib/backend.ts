import type { ApiInit } from "./api-server"
import { UnreachableError } from "./errors"

const TIME_LIMIT_MS = 30_000

const baseUrl = () => (process.env.BACKEND_API_BASE_URL || "http://127.0.0.1:8088/api/v1").replace(/\/+$/, "")

/** Whether the backend answers at all, asked of what it has for monitors. */
export async function backendAnswers(): Promise<boolean> {
  try {
    const headers = { "X-Forwarded-Proto": "https" }
    return (await fetch(new URL("/health", baseUrl()), { headers, cache: "no-store", signal: AbortSignal.timeout(3000) })).ok
  } catch {
    return false
  }
}

async function ask(path: string, init: ApiInit, accept: string, token?: string, forwardedFor?: string | null): Promise<{ status: number; text: string }> {
  // In production the backend sends plain http to https. Nothing between here and there says
  // that the person did come over https.
  const headers: Record<string, string> = { Accept: accept, "X-Forwarded-Proto": "https" }
  if (token) headers.Authorization = `Bearer ${token}`
  if (forwardedFor) headers["X-Forwarded-For"] = forwardedFor
  if (init.body !== undefined) headers["Content-Type"] = "application/json"
  try {
    const response = await fetch(new URL(baseUrl() + path), {
      method: init.method ?? "GET",
      headers,
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      cache: "no-store",
      signal: AbortSignal.timeout(TIME_LIMIT_MS),
    })
    return { status: response.status, text: await response.text() }
  } catch (cause) {
    throw new UnreachableError({ cause })
  }
}

function parsed(text: string): unknown {
  let body: unknown = null
  try {
    if (text) body = JSON.parse(text)
  } catch {
    // An error page from something in between. The status says enough.
  }
  return body
}

/**
 * One call to the real backend. `body` of the answer is null when it isn't JSON.
 *
 * `forwardedFor` is what the web server in front says about where the person is. The backend counts wrong passwords
 * and new accounts per address, and would otherwise take everybody for this server.
 */
export async function callBackend(
  path: string,
  init: ApiInit,
  token?: string,
  forwardedFor?: string | null,
): Promise<{ status: number; body: unknown }> {
  const { status, text } = await ask(path, init, "application/json", token, forwardedFor)
  return { status, body: parsed(text) }
}

/** The same for a CSV file. Its `body` is the text, but a refusal's is what the backend says in JSON. */
export async function callBackendText(
  path: string,
  token: string,
  forwardedFor?: string | null,
): Promise<{ status: number; body: unknown }> {
  const { status, text } = await ask(path, {}, "text/csv", token, forwardedFor)
  return { status, body: status >= 400 ? parsed(text) : text }
}
