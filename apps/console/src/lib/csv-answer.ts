import { sendText } from "./api-server"
import { ApiError, UnreachableError } from "./errors"

/** A table of the backend as a file, with those of the request's parameters that are in `names`.
 * The proxy for everything else passes on JSON only. */
export async function csvAnswer(request: Request, path: string, names: readonly string[], file: string): Promise<Response> {
  const asked = new URL(request.url).searchParams
  const filter = new URLSearchParams()
  for (const name of names) {
    const value = asked.get(name)
    if (value) filter.set(name, value)
  }
  const query = filter.toString()
  try {
    return new Response(await sendText(`${path}${query && `?${query}`}`), {
      headers: { "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": `attachment; filename="${file}"` },
    })
  } catch (error) {
    if (error instanceof ApiError) return Response.json(error.body, { status: error.status })
    if (error instanceof UnreachableError) return Response.json({ detail: error.message }, { status: 503 })
    throw error
  }
}
