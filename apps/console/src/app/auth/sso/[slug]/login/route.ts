import { askWithoutSession, usesSampleData } from "@/lib/api-server"
import { UnreachableError } from "@/lib/errors"
import { backToSignIn, callbackAddress, goTo, noteState, publicOrigin, somewhere } from "@/lib/sso"
import { textIn } from "@/lib/start-from"

/** Starts single sign-on for a team. People also open this address from a link their team gave them. */
export async function GET(request: Request, { params }: { params: Promise<{ slug: string }> }): Promise<Response> {
  if (usesSampleData()) return goTo("/projects")
  const { slug } = await params
  const next = somewhere(new URL(request.url).searchParams.get("next"))
  const back = new URLSearchParams({ redirect_uri: callbackAddress(publicOrigin(request.headers)) })
  try {
    const { status, body } = await askWithoutSession(
      `/auth/sso/${encodeURIComponent(slug)}/authorize?${back}`, {}, request.headers.get("X-Forwarded-For"),
    )
    const address = textIn(body, "authorize_url")
    const state = URL.canParse(address) ? new URL(address).searchParams.get("state") : null
    if (status >= 400 || !state) return backToSignIn("unavailable", next)
    await noteState(state, next)
    return goTo(address)
  } catch (error) {
    if (error instanceof UnreachableError) return backToSignIn("unreachable", next)
    throw error
  }
}
