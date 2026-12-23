/** For monitors: this server answers. It says nothing about the backend. */
export function GET(): Response {
  return Response.json({ ok: true }, { headers: { "Cache-Control": "no-store" } })
}

export const dynamic = "force-dynamic"
