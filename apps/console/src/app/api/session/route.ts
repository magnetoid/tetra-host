import { after } from "next/server"

import { usesSampleData } from "@/lib/api-server"
import { callBackend } from "@/lib/backend"
import { ApiError, UnreachableError } from "@/lib/errors"
import { isSameOrigin, refuseOtherSites } from "@/lib/same-origin"
import { endSession, readToken, startSession } from "@/lib/session"
import { refuse, textIn } from "@/lib/start-from"

/** Sign in. The token goes into a cookie that scripts can't read, never into the answer. */
export async function POST(request: Request): Promise<Response> {
  if (!isSameOrigin(request)) return refuseOtherSites()
  const given: unknown = await request.json().catch(() => null)
  const text = (name: string) => textIn(given, name)
  const email = text("email").trim()
  const password = text("password")
  const code = text("code").replace(/\s/g, "")
  if (!email || !password) return refuse(400, "Enter your email and password.")
  try {
    const body = { email, password, ...(code && { code }) }
    const answer = await callBackend("/auth/login", { method: "POST", body }, undefined, request.headers.get("X-Forwarded-For"))
    const { token, detail } = (answer.body ?? {}) as { token?: unknown; detail?: unknown }
    if (answer.status === 200 && typeof token === "string" && token) {
      await startSession(token)
      return new Response(null, { status: 204 })
    }
    if (detail === "2fa_required") return refuse(401, "Enter the code from your authenticator app.", { needsCode: true })
    return refuse(answer.status >= 400 ? answer.status : 502, new ApiError(answer.status, answer.body).message)
  } catch (error) {
    if (error instanceof UnreachableError) return refuse(503, error.message)
    throw error
  }
}

/** Sign out. The backend writes it into the audit log, but nobody stays signed in because it doesn't answer. */
export async function DELETE(request: Request): Promise<Response> {
  if (!isSameOrigin(request)) return refuseOtherSites()
  const token = await readToken()
  await endSession()
  if (token && !usesSampleData()) {
    const address = request.headers.get("X-Forwarded-For")
    after(() => callBackend("/auth/logout", { method: "POST" }, token, address).catch(() => undefined))
  }
  return new Response(null, { status: 204 })
}
