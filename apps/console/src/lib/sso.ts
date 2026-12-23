import { cookies } from "next/headers"

/** Holds what the identity provider has to send back, in the browser that started the sign-in. */
const STATE_COOKIE = "tetra_sso_state"
const COOKIE = { httpOnly: true, sameSite: "lax", secure: process.env.NODE_ENV === "production", path: "/auth/sso" } as const

export async function noteState(state: string): Promise<void> {
  // The backend accepts the way back for 10 minutes.
  ;(await cookies()).set(STATE_COOKIE, state, { ...COOKIE, maxAge: 600 })
}

/** Whether this browser started the sign-in that `state` ends. Works once. */
export async function takeState(state: string): Promise<boolean> {
  const jar = await cookies()
  const noted = jar.get(STATE_COOKIE)?.value
  jar.set(STATE_COOKIE, "", { ...COOKIE, maxAge: 0 })
  return noted !== undefined && noted === state
}

/** Why it didn't work, by the code in the sign-in page's address. The text itself is never taken from there. */
const PROBLEMS = {
  unavailable: "Single sign-on isn't available for this team. Check the team's short name, or sign in with your password.",
  cancelled: "The sign-in was cancelled at your identity provider.",
  expired: "The sign-in took too long, or was started in another browser. Try again.",
  "not-allowed": "This team doesn't accept your account. Ask an owner of the team.",
  "other-team": "Your email address already belongs to an account in another team.",
  failed: "Your identity provider didn't confirm the sign-in. Try again.",
  unreachable: "The server didn't answer. Try again.",
} as const
export type SsoProblem = keyof typeof PROBLEMS

export function ssoProblemText(code: unknown): string | null {
  return typeof code === "string" && Object.hasOwn(PROBLEMS, code) ? PROBLEMS[code as SsoProblem] : null
}

/** Goes to an address, for route handlers. Behind a proxy this server doesn't know its own host, so it can be a path. */
export function goTo(address: string): Response {
  return new Response(null, { status: 303, headers: { Location: address, "Cache-Control": "no-store" } })
}

export const backToSignIn = (problem: SsoProblem) => goTo(`/auth/login?sso=${problem}`)

/** Where people reach this console, such as https://console.example.com. */
export function publicOrigin(headers: Headers): string {
  const host = headers.get("X-Forwarded-Host") ?? headers.get("Host") ?? "localhost"
  return `${headers.get("X-Forwarded-Proto") ?? "https"}://${host}`
}

/** What identity providers have on file, so it must never change. */
export const callbackAddress = (origin: string) => `${origin}/auth/sso/callback`
