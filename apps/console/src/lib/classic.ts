/**
 * The dashboard from before this one (`apps/web`). It can run beside this console, under /classic,
 * for the screens that aren't here yet. Both use the same sign-in.
 *
 * On while `TETRA_CLASSIC_URL`, the address where its server listens, is set during the build.
 */
const PATH = "/classic"

type Rule = { source: string; destination: string }

/** Its screens that this console has no address of its own for. */
const SCREENS = [
  "ai", "docs", "jobs", "marketplace", "monitors", "status", "storage", "team",
]

/** Screens that moved here under another address. The first match wins. */
const MOVED: Record<string, string> = {
  "/dns/:path*": "/domains",
  // A domain's mail is its Mail tab.
  "/mail": "/domains",
  "/mail/:path*": "/domains",
  "/databases": "/projects",
  // Looks up which project and environment the database is in.
  "/databases/:id": "/go/database/:id",
  "/apps": "/new/template",
  // An app's own pages, such as metrics and errors, have no place here yet.
  "/apps/:project/:path*": `${PATH}/apps/:project/:path*`,
  "/dashboard/:path*": "/projects",
  "/deploys/:path*": "/projects",
  "/logs/:path*": "/projects",
  "/super-admin/:path*": "/admin",
  "/tenants/:path*": "/admin/teams",
  "/plans/:path*": "/admin/plans",
  "/credits/:path*": "/admin/ai-credits",
  "/audit/:path*": "/admin/audit-log",
}

export function classicRewrites(url: string | undefined): Rule[] {
  if (!url) return []
  // Two rules, because its own address for the first has no slash at the end.
  const all = ["", "/:path*"].map((rest) => ({ source: `${PATH}${rest}`, destination: `${url}${PATH}${rest}` }))
  // Tabs that were open when this console took its place, and monitors, still ask at the old address.
  const before = ["/api/auth/logout", "/api/stream/:path*", "/api/health"]
  return [...all, ...before.map((source) => ({ source, destination: `${url}${PATH}${source}` }))]
}

/** People have bookmarks, invitations in their mail, and sign-in addresses registered elsewhere. */
export function classicRedirects(url: string | undefined): (Rule & { permanent: boolean })[] {
  if (!url) return []
  const there = [
    ...SCREENS.map((screen) => `/${screen}/:path*`),
    "/auth/register", "/auth/accept-invite", "/auth/sso/:path*",
  ]
  // Not for good: each screen moves back here once it is built.
  return [
    ...there.map((source) => ({ source, destination: `${PATH}${source}`, permanent: false })),
    ...Object.entries(MOVED).map(([source, destination]) => ({ source, destination, permanent: false })),
  ]
}

/**
 * The address of one of its screens, or null without a classic dashboard. Link it with a plain <a>:
 * it is another app, so the router can't open it.
 */
export function classicHref(screen: string): string | null {
  return process.env.NEXT_PUBLIC_CLASSIC === "1" ? `${PATH}${screen}` : null
}
