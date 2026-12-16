/**
 * Where this console is served from: "" at an address of its own, or "/classic" beside the new
 * console (`apps/console`), which passes everything under that path on to it.
 *
 * Next adds it to `<Link>`, the router and `redirect()`. Addresses for `fetch`, forms, images and
 * plain links need `withBase`.
 */
export const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? ""

export const withBase = (path: string) => `${BASE_PATH}${path}`

/** The sign-in of the whole site. Beside the new console that is the new console's. */
export const SIGN_IN = "/auth/login"
