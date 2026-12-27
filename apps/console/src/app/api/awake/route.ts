import { readFileSync } from "node:fs"
import path from "node:path"

import { usesSampleData } from "@/lib/api-server"
import { backendAnswers } from "@/lib/backend"

/** The build that this server runs. A build in development has none. */
const build = (() => {
  try {
    return readFileSync(path.join(process.cwd(), process.env.TETRA_NEXT_DIST_DIR || ".next", "BUILD_ID"), "utf8").trim()
  } catch {
    return ""
  }
})()

/** Open pages ask this before they are read again: does the panel answer, both halves of it, and is it still the same? */
export async function GET(): Promise<Response> {
  const up = usesSampleData() || (await backendAnswers())
  return Response.json({ build }, { status: up ? 200 : 503, headers: { "Cache-Control": "no-store" } })
}

export const dynamic = "force-dynamic"
