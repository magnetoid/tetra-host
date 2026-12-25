import { isSameOrigin, refuseOtherSites } from "@/lib/same-origin"
import { PASSWORD_LENGTH, PASSWORD_TOO_SHORT, refuse, startFrom, textIn } from "@/lib/start-from"

/** Accepts an invitation to a team: makes the account and signs in. */
export async function POST(request: Request): Promise<Response> {
  if (!isSameOrigin(request)) return refuseOtherSites()
  const given: unknown = await request.json().catch(() => null)
  const token = textIn(given, "token")
  const full_name = textIn(given, "full_name").trim()
  const password = textIn(given, "password")
  if (!token) return refuse(400, "This invitation link isn't complete.")
  if (!full_name || full_name.length > 120) return refuse(400, "Enter a name of at most 120 characters.")
  if (password.length < PASSWORD_LENGTH) return refuse(400, PASSWORD_TOO_SHORT)
  return startFrom("/auth/accept-invite", { token, full_name, password }, request.headers.get("X-Forwarded-For"))
}
