import { askWithoutSession } from "./api-server"
import { ApiError, UnreachableError } from "./errors"
import { startSession } from "./session"

export const refuse = (status: number, detail: string, more: object = {}) => Response.json({ detail, ...more }, { status })

/** The text of one field somebody filled in. */
export function textIn(given: unknown, name: string): string {
  const value = (given as Record<string, unknown> | null)?.[name]
  return typeof value === "string" ? value : ""
}

export const PASSWORD_LENGTH = 10
export const PASSWORD_TOO_SHORT = `Use at least ${PASSWORD_LENGTH} characters for the password.`

/** Asks the backend for a session at `path` and starts it. The token never goes into the answer. */
export async function startFrom(path: string, body: object, forwardedFor?: string | null): Promise<Response> {
  try {
    const answer = await askWithoutSession(path, { method: "POST", body }, forwardedFor)
    if (answer.status >= 400) return refuse(answer.status, new ApiError(answer.status, answer.body).message)
    const token = textIn(answer.body, "token")
    if (!token) return refuse(409, "We couldn't sign you in. If you already have an account, sign in with it.")
    await startSession(token)
    return new Response(null, { status: 204 })
  } catch (error) {
    if (error instanceof UnreachableError) return refuse(503, error.message)
    throw error
  }
}
