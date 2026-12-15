import { api, type ApiInit } from "@/lib/api-server"
import { ApiError, NotConnectedError } from "@/lib/errors"

type Context = { params: Promise<{ path: string[] }> }

async function forward(request: Request, { params }: Context): Promise<Response> {
  const { path } = await params
  const target = `/${path.map(encodeURIComponent).join("/")}${new URL(request.url).search}`
  const text = request.method === "GET" ? "" : await request.text()
  try {
    const body = text ? (JSON.parse(text) as unknown) : undefined
    const result = await api(target, { method: request.method as ApiInit["method"], body })
    return result === undefined ? new Response(null, { status: 204 }) : Response.json(result)
  } catch (error) {
    if (error instanceof ApiError) return Response.json(error.body, { status: error.status })
    if (error instanceof NotConnectedError) return Response.json({ detail: error.message }, { status: 503 })
    if (error instanceof SyntaxError) return Response.json({ detail: "The request couldn't be read." }, { status: 400 })
    throw error
  }
}

export { forward as DELETE, forward as GET, forward as PATCH, forward as POST, forward as PUT }
