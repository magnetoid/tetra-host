import { resetSampleStore } from "@/lib/api-server"

/** Puts the sample data back between browser tests. Without sample data it doesn't exist. */
export async function POST(): Promise<Response> {
  if (process.env.TETRA_SAMPLE_DATA !== "1") return new Response(null, { status: 404 })
  resetSampleStore()
  return new Response(null, { status: 204 })
}
