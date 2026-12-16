import { cookies } from "next/headers"

// The same cookie as apps/web, so that people stay signed in when this console replaces it.
export const SESSION_COOKIE = "tetra_host_console_session"

export async function readToken(): Promise<string | undefined> {
  return (await cookies()).get(SESSION_COOKIE)?.value
}

export async function startSession(token: string): Promise<void> {
  ;(await cookies()).set(SESSION_COOKIE, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
    // As long as the backend accepts the token (session_max_age_seconds).
    maxAge: 60 * 60 * 12,
  })
}

export async function endSession(): Promise<void> {
  ;(await cookies()).delete(SESSION_COOKIE)
}
