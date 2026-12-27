import { askBeforeSignIn } from "@/lib/ask-before-sign-in"
import { isSameOrigin, refuseOtherSites } from "@/lib/same-origin"
import { PASSWORD_LENGTH, PASSWORD_TOO_SHORT, refuse, textIn } from "@/lib/start-from"

/** Sets a new password with what a link from the panel's email carries. Nobody is signed in by it. */
export async function POST(request: Request): Promise<Response> {
  if (!isSameOrigin(request)) return refuseOtherSites()
  const given: unknown = await request.json().catch(() => null)
  const token = textIn(given, "token")
  const password = textIn(given, "password")
  if (!token || token.length > 200) return refuse(400, "This link doesn't work any more. Ask for a new one.")
  if (password.length < PASSWORD_LENGTH) return refuse(400, PASSWORD_TOO_SHORT)
  return askBeforeSignIn("/auth/reset", { token, password }, request)
}
