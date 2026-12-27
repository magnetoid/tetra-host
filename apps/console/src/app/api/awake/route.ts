import { usesSampleData } from "@/lib/api-server"
import { backendAnswers } from "@/lib/backend"
import { build } from "@/lib/build"

/** Open pages ask this before they are read again: does the panel answer, both halves of it, and is it still the same? */
export async function GET(): Promise<Response> {
  const up = usesSampleData() || (await backendAnswers())
  return Response.json({ build }, { status: up ? 200 : 503, headers: { "Cache-Control": "no-store" } })
}

export const dynamic = "force-dynamic"
