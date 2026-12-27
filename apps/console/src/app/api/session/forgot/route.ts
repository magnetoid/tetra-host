import { askBeforeSignIn } from "@/lib/ask-before-sign-in"
import { isSameOrigin, refuseOtherSites } from "@/lib/same-origin"
import { refuse, textIn } from "@/lib/start-from"

/** Asks for a link for a new password. The answer is the same whether or not the address has an account. */
export async function POST(request: Request): Promise<Response> {
  if (!isSameOrigin(request)) return refuseOtherSites()
  const email = textIn(await request.json().catch(() => null), "email").trim()
  if (!/^[^\s@]+@[^\s@]+$/.test(email) || email.length > 320) return refuse(400, "Enter your email address.")
  return askBeforeSignIn("/auth/forgot", { email }, request, true)
}
