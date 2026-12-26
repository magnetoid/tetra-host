/**
 * The dashboard from before this one (`apps/web`). It can run beside this console, under /classic,
 * as a way back until it is deleted. Both use the same sign-in.
 *
 * On while `TETRA_CLASSIC_URL`, the address where its server listens, is set during the build.
 */
const PATH = "/classic"

type Rule = { source: string; destination: string }

/** Screens that moved here under another address. The first match wins. */
const MOVED: Record<string, string> = {
  "/ai/:path*": "/settings/ai-access",
  "/jobs/:path*": "/settings/cron-jobs",
  "/marketplace/:path*": "/settings/add-ons",
  "/monitors/:path*": "/settings/uptime",
  "/storage/:path*": "/settings/storage",
  "/team/:path*": "/settings/members",
  "/dns/:path*": "/domains",
  // A domain's mail is its Mail tab.
  "/mail/:path*": "/domains",
  "/databases": "/projects",
  // Looks up which project and environment the database is in.
  "/databases/:id": "/go/database/:id",
  "/apps": "/new/template",
  // Looks up which project and environment the app is in.
  "/apps/:name/:path*": "/go/app/:name/:path*",
  "/dashboard/:path*": "/projects",
  "/deploys/:path*": "/projects",
  "/logs/:path*": "/projects",
  "/super-admin/:path*": "/admin",
  "/tenants/:path*": "/admin/accounts",
  "/plans/:path*": "/admin/plans",
  "/credits/:path*": "/admin/ai-credits",
  "/audit/:path*": "/admin/audit-log",
}

export function classicRewrites(url: string | undefined): Rule[] {
  if (!url) return []
  // Two rules, because its own address for the first has no slash at the end.
  const all = ["", "/:path*"].map((rest) => ({ source: `${PATH}${rest}`, destination: `${url}${PATH}${rest}` }))
  // Tabs that were open when this console took its place still ask at the old address.
  const before = ["/api/auth/logout", "/api/stream/:path*"]
  return [...all, ...before.map((source) => ({ source, destination: `${url}${PATH}${source}` }))]
}

/** People have bookmarks. These stay when the classic dashboard is gone. */
export function classicRedirects(url: string | undefined): (Rule & { permanent: boolean })[] {
  const moved = Object.entries(MOVED)
  // Its sign-in page starts single sign-on here, because that ends here and only accepts what it started.
  if (url) moved.push([`${PATH}/auth/sso/:slug/login`, "/auth/sso/:slug/login"])
  // The page itself can't ask for the code of two-step sign-in.
  if (url) moved.push([`${PATH}/auth/login`, "/auth/login"])
  return moved.map(([source, destination]) => ({ source, destination, permanent: false }))
}

/**
 * The address of one of its screens, or null without a classic dashboard. Link it with a plain <a>:
 * it is another app, so the router can't open it.
 */
export function classicHref(screen: string): string | null {
  return process.env.NEXT_PUBLIC_CLASSIC === "1" ? `${PATH}${screen}` : null
}
