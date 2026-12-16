/**
 * Whether the panel itself sent this request. Browsers say so in a header that pages can't change.
 *
 * The session cookie is also sent for requests from sibling addresses, and customers' apps can live
 * on those, so a change must not be taken from them. Callers that aren't browsers don't send it.
 */
export function isSameOrigin(request: Request): boolean {
  const { headers } = request
  const site = headers.get("Sec-Fetch-Site")
  if (site !== null) return site === "same-origin"
  // Safari before 16.4 doesn't send it, but does say where a change comes from.
  const origin = headers.get("Origin")
  if (origin === null) return true
  const here = headers.get("X-Forwarded-Host") ?? headers.get("Host")
  return URL.canParse(origin) && new URL(origin).host === here
}

export function refuseOtherSites(): Response {
  return Response.json({ detail: "This request came from another site." }, { status: 403 })
}
