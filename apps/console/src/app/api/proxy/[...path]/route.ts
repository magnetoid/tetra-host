import { send, type ApiInit } from "@/lib/api-server"
import { ApiError, NotBuiltError, UnreachableError } from "@/lib/errors"
import { isSameOrigin, refuseOtherSites } from "@/lib/same-origin"
import { startSession } from "@/lib/session"

type Context = { params: Promise<{ path: string[] }> }

async function forward(request: Request, { params }: Context): Promise<Response> {
  if (request.method !== "GET" && !isSameOrigin(request)) return refuseOtherSites()
  const { path } = await params
  // These would climb out of /api/v1 to the rest of the backend.
  if (path.some((part) => part === "." || part === "..")) {
    return Response.json({ detail: "There is nothing at this address." }, { status: 400 })
  }
  const target = `/${path.map(encodeURIComponent).join("/")}${new URL(request.url).search}`
  const text = request.method === "GET" ? "" : await request.text()
  try {
    const body = text ? (JSON.parse(text) as unknown) : undefined
    const result = await send(target, { method: request.method as ApiInit["method"], body })
    if (path.join("/") === "account/password") return await goOn(result)
    return result === undefined ? new Response(null, { status: 204 }) : Response.json(result)
  } catch (error) {
    if (error instanceof ApiError) return Response.json(error.body, { status: error.status })
    if (error instanceof UnreachableError) return Response.json({ detail: error.message, code: "no_answer" }, { status: 503 })
    if (error instanceof NotBuiltError) return Response.json({ detail: error.message }, { status: 501 })
    if (error instanceof SyntaxError) return Response.json({ detail: "The request couldn't be read." }, { status: 400 })
    throw error
  }
}

/** A new password ends every sign-in. The one here goes on with a new token, which scripts never see. */
async function goOn(result: unknown): Promise<Response> {
  const { token, ...rest } = result as { token?: string }
  if (token) await startSession(token)
  return Response.json(rest)
}

export { forward as DELETE, forward as GET, forward as PATCH, forward as POST, forward as PUT }
