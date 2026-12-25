/** Whether Overview shows the project as a map or as a list. */
export type OverviewView = "map" | "list"

/** A cookie, so that the server draws the right one the first time. */
export const VIEW_COOKIE = "tetra-overview"

const known = (view: string | null | undefined): OverviewView | null => (view === "map" || view === "list" ? view : null)

/** What the address asks for, then what this browser chose last. On a phone the list comes first. */
export function overviewView(asked: string | undefined, remembered: string | undefined, userAgent: string | null): OverviewView {
  return known(asked) ?? known(remembered) ?? (/\bMobile\b|iPhone/.test(userAgent ?? "") ? "list" : "map")
}

/** Client-only. */
export function rememberView(view: OverviewView): void {
  document.cookie = `${VIEW_COOKIE}=${view}; path=/; max-age=${60 * 60 * 24 * 365}; samesite=lax`
}
