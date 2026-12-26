import { askWithoutSession } from "@/lib/api-server"
import { UnreachableError } from "@/lib/errors"
import { startSession } from "@/lib/session"
import { backToSignIn, callbackAddress, goTo, publicOrigin, takeNext, takeState, type SsoProblem } from "@/lib/sso"
import { textIn } from "@/lib/start-from"

const PROBLEM: Record<number, SsoProblem> = { 400: "expired", 403: "not-allowed", 404: "unavailable", 409: "other-team" }

/** Where the identity provider sends people back to. */
export async function GET(request: Request): Promise<Response> {
  const query = new URL(request.url).searchParams
  const code = query.get("code") ?? ""
  const state = query.get("state") ?? ""
  // Always taken, so that it can't be used again. Without it, somebody could be signed in to
  // another person's account by opening a link.
  const startedHere = await takeState(state)
  const next = await takeNext()
  if (query.has("error")) return backToSignIn("cancelled", next)
  if (!code || !startedHere) return backToSignIn("expired", next)
  try {
    const answer = await askWithoutSession("/auth/sso/callback", {
      method: "POST",
      body: { code, state, redirect_uri: callbackAddress(publicOrigin(request.headers)) },
    }, request.headers.get("X-Forwarded-For"))
    const token = textIn(answer.body, "token")
    if (answer.status >= 400 || !token) return backToSignIn(PROBLEM[answer.status] ?? "failed", next)
    await startSession(token)
    return goTo(next ?? "/projects")
  } catch (error) {
    if (error instanceof UnreachableError) return backToSignIn("unreachable", next)
    throw error
  }
}
