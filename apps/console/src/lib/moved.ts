/** Screens of this console that got another address. What comes after the ? goes along by itself. */
const MOVED: Record<string, string> = {
  "/projects/:project/settings/storage": "/projects/:project/storage",
  "/account/security": "/account/profile",
  "/account/api-keys": "/account/profile",
  "/admin/teams": "/admin/accounts",
}

/** Where the screens of the dashboard from before this console are now. The first match wins. */
const BEFORE: Record<string, string> = {
  "/ai/:path*": "/settings/ai-access",
  "/jobs/:path*": "/settings/cron-jobs",
  // The page itself is where apps are now.
  "/marketplace/:path+": "/settings/add-ons",
  "/monitors/:path*": "/settings/uptime",
  "/storage/:path*": "/settings/storage",
  "/team/:path*": "/settings/members",
  "/dns/:path*": "/domains",
  // A domain's mail is its Mail tab.
  "/mail/:path*": "/domains",
  "/databases": "/projects",
  // Looks up which project and environment the database is in.
  "/databases/:id": "/go/database/:id",
  "/apps": "/marketplace",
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
  // Its address at the end. The links in its invitations work for 14 days.
  "/classic/auth/accept-invite": "/auth/accept-invite",
  "/classic/:path*": "/projects",
}

/** People have bookmarks, and mails hold links. */
export function movedRedirects(): { source: string; destination: string; permanent: boolean }[] {
  return Object.entries({ ...MOVED, ...BEFORE }).map(([source, destination]) => ({ source, destination, permanent: false }))
}
