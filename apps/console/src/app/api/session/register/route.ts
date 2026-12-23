import { isSameOrigin, refuseOtherSites } from "@/lib/same-origin"
import { PASSWORD_LENGTH, PASSWORD_TOO_SHORT, refuse, startFrom, textIn } from "@/lib/start-from"

/** Makes a new team with its owner, and signs them in. A platform admin still has to approve the team. */
export async function POST(request: Request): Promise<Response> {
  if (!isSameOrigin(request)) return refuseOtherSites()
  const given: unknown = await request.json().catch(() => null)
  const org_name = textIn(given, "org_name").trim()
  const email = textIn(given, "email").trim()
  const password = textIn(given, "password")
  if (!org_name || org_name.length > 120) return refuse(400, "Enter a team name of at most 120 characters.")
  if (!/^[^\s@]+@[^\s@]+$/.test(email)) return refuse(400, "Enter your email address.")
  if (password.length < PASSWORD_LENGTH) return refuse(400, PASSWORD_TOO_SHORT)
  return startFrom("/auth/signup", { org_name, email, password }, request.headers.get("X-Forwarded-For"))
}
