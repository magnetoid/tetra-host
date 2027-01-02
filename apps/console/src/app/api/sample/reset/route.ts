import { resetSampleStore } from "@/lib/api-server"

/**
 * Puts the sample data back between browser tests, with one more project that is hard to show for `?hard-case`,
 * and with somebody signed in who was given only some projects for `?limited`.
 * Without sample data it doesn't exist.
 */
export async function POST(request: Request): Promise<Response> {
  if (process.env.TETRA_SAMPLE_DATA !== "1") return new Response(null, { status: 404 })
  const asked = new URL(request.url).searchParams
  resetSampleStore({ hardCase: asked.has("hard-case"), limited: asked.has("limited") })
  return new Response(null, { status: 204 })
}
