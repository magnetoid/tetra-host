/**
 * Whether the panel itself sent this request. Browsers say so in a header that pages can't change.
 *
 * The session cookie is also sent for requests from sibling addresses, and customers' apps can live
 * on those, so a change must not be taken from them. Callers that aren't browsers don't send it.
 */
export function isSameOrigin(request: Request): boolean {
  const site = request.headers.get("Sec-Fetch-Site")
  return site === null || site === "same-origin"
}

export function refuseOtherSites(): Response {
  return Response.json({ detail: "This request came from another site." }, { status: 403 })
}
