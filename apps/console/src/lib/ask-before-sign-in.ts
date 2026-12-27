import { askWithoutSession } from "./api-server"
import { ApiError, UnreachableError } from "./errors"
import { refuse } from "./start-from"

/**
 * One request to the backend for somebody who isn't signed in and stays so. `whatever`: the caller's answer is the
 * same for everything the backend says below 500, so that it tells nothing.
 */
export async function askBeforeSignIn(path: string, body: object, request: Request, whatever = false): Promise<Response> {
  try {
    const answer = await askWithoutSession(path, { method: "POST", body }, request.headers.get("X-Forwarded-For"))
    if (answer.status >= 500) return refuse(503, "The server didn't answer. Try again in a moment.")
    if (answer.status >= 400 && !whatever) return refuse(answer.status, new ApiError(answer.status, answer.body).message)
    return Response.json({ ok: true })
  } catch (error) {
    if (error instanceof UnreachableError) return refuse(503, error.message)
    throw error
  }
}
