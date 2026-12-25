import { BACKEND_API_BASE_URL } from "@/lib/env"

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = "ApiError"
    this.status = status
  }
}

type FetchBackendOptions = {
  token?: string
  method?: string
  body?: unknown
  searchParams?: Record<string, string | undefined>
  /** What the web server in front says about where the person is. The backend counts wrong passwords by address. */
  forwardedFor?: string | null
}

function buildUrl(path: string, searchParams?: Record<string, string | undefined>): URL {
  const normalizedPath = path.replace(/^\//, "")
  const base = BACKEND_API_BASE_URL.endsWith("/")
    ? BACKEND_API_BASE_URL
    : `${BACKEND_API_BASE_URL}/`
  const url = new URL(normalizedPath, base)

  if (searchParams) {
    for (const [key, value] of Object.entries(searchParams)) {
      if (value !== undefined) {
        url.searchParams.set(key, value)
      }
    }
  }

  return url
}

export async function fetchBackend<T>(
  path: string,
  options: FetchBackendOptions = {},
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
    // The backend runs HTTPSRedirectMiddleware; over loopback there's no nginx to
    // set this, so declare the (TLS-terminated) origin scheme or it 307s to https.
    "X-Forwarded-Proto": "https",
  }

  if (options.token) {
    headers.Authorization = `Bearer ${options.token}`
  }

  if (options.forwardedFor) {
    headers["X-Forwarded-For"] = options.forwardedFor
  }

  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json"
  }

  const response = await fetch(buildUrl(path, options.searchParams), {
    method: options.method ?? "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    cache: "no-store",
  })

  if (!response.ok) {
    let detail = response.statusText
    try {
      const payload = (await response.json()) as { detail?: string }
      if (payload.detail) {
        detail = payload.detail
      }
    } catch {
      // Keep status text fallback.
    }
    throw new ApiError(response.status, detail)
  }

  if (response.status === 204) {
    return undefined as T
  }

  return (await response.json()) as T
}

export async function proxyBackendRequest(
  path: string,
  request: Request,
  token?: string,
): Promise<Response> {
  const url = buildUrl(path, Object.fromEntries(new URL(request.url).searchParams.entries()))
  const headers = new Headers()
  headers.set("Accept", "application/json")
  headers.set("X-Forwarded-Proto", "https")

  const forwardedFor = request.headers.get("X-Forwarded-For")
  if (forwardedFor) {
    headers.set("X-Forwarded-For", forwardedFor)
  }

  const contentType = request.headers.get("content-type")
  if (contentType) {
    headers.set("Content-Type", contentType)
  }

  if (token) {
    headers.set("Authorization", `Bearer ${token}`)
  }

  const body =
    request.method === "GET" || request.method === "HEAD" ? undefined : await request.text()

  const response = await fetch(url, {
    method: request.method,
    headers,
    body,
    cache: "no-store",
  })

  const responseBody = await response.text()
  const passthrough: Record<string, string> = {
    "Content-Type": response.headers.get("content-type") ?? "application/json",
  }
  // Preserve attachment semantics for file downloads (e.g. CSV export).
  const disposition = response.headers.get("content-disposition")
  if (disposition) {
    passthrough["Content-Disposition"] = disposition
  }
  // 204/205/304 must not carry a body: `new Response("", {status: 204})` throws, which
  // turned every successful 204 DELETE into a 500 for the console.
  const bodyless = response.status === 204 || response.status === 205 || response.status === 304
  return new Response(bodyless ? null : responseBody, {
    status: response.status,
    headers: passthrough,
  })
}
