import { resetSampleStore } from "@/lib/api-server"

/**
 * Puts the sample data back between browser tests, with one more project that is hard to show for `?hard-case`.
 * Without sample data it doesn't exist.
 */
export async function POST(request: Request): Promise<Response> {
  if (process.env.TETRA_SAMPLE_DATA !== "1") return new Response(null, { status: 404 })
  resetSampleStore({ hardCase: new URL(request.url).searchParams.has("hard-case") })
  return new Response(null, { status: 204 })
}
