const HERE = "http://here.invalid"

/** Where to go after signing in: an address in this panel, never another site. */
export function safeNext(value: unknown): string {
  // Parsed the way a browser does, which reads "/\x" and "/<tab>/x" as another site.
  if (typeof value === "string" && value.startsWith("/") && URL.canParse(value, HERE)) {
    const { origin, pathname, search } = new URL(value, HERE)
    // "/.//x" stays here when parsed, but leaves "//x", which is another site again.
    if (origin === HERE && !pathname.startsWith("//") && !pathname.startsWith("/auth/")) return pathname + search
  }
  return "/projects"
}

/** The sign-in page, with the way back. */
export function signInAddress(from: string | null | undefined): string {
  return `/auth/login?next=${encodeURIComponent(safeNext(from))}`
}
