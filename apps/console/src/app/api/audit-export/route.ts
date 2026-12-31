import { sendText } from "@/lib/api-server"
import { ApiError, UnreachableError } from "@/lib/errors"

/** The audit log as a file. The proxy next to this one passes on JSON only. */
export async function GET(request: Request): Promise<Response> {
  const asked = new URL(request.url).searchParams
  const filter = new URLSearchParams()
  for (const name of ["action", "actor", "account"]) {
    const value = asked.get(name)
    if (value) filter.set(name, value)
  }
  const query = filter.toString()
  try {
    return new Response(await sendText(`/audit/export.csv${query && `?${query}`}`), {
      headers: {
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Disposition": 'attachment; filename="audit-log.csv"',
      },
    })
  } catch (error) {
    if (error instanceof ApiError) return Response.json(error.body, { status: error.status })
    if (error instanceof UnreachableError) return Response.json({ detail: error.message }, { status: 503 })
    throw error
  }
}
