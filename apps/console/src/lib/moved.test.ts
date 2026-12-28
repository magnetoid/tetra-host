import { expect, it } from "vitest"

import { movedRedirects } from "./moved"

it("keeps old addresses working, also those of the dashboard before this one", () => {
  expect(Object.fromEntries(movedRedirects().map((r) => [r.source, r.destination]))).toEqual({
    // What comes after the ? goes along by itself.
    "/projects/:project/settings/storage": "/projects/:project/storage",
    "/account/security": "/account/profile",
    "/account/api-keys": "/account/profile",
    "/admin/teams": "/admin/accounts",
    "/ai/:path*": "/settings/ai-access",
    "/jobs/:path*": "/settings/cron-jobs",
    "/marketplace/:path*": "/settings/add-ons",
    "/monitors/:path*": "/settings/uptime",
    "/storage/:path*": "/settings/storage",
    "/team/:path*": "/settings/members",
    "/dns/:path*": "/domains",
    "/mail/:path*": "/domains",
    "/databases": "/projects",
    "/databases/:id": "/go/database/:id",
    "/apps": "/new/template",
    "/apps/:name/:path*": "/go/app/:name/:path*",
    "/dashboard/:path*": "/projects",
    "/deploys/:path*": "/projects",
    "/logs/:path*": "/projects",
    "/super-admin/:path*": "/admin",
    "/tenants/:path*": "/admin/accounts",
    "/plans/:path*": "/admin/plans",
    "/credits/:path*": "/admin/ai-credits",
    "/audit/:path*": "/admin/audit-log",
    "/classic/auth/accept-invite": "/auth/accept-invite",
    "/classic/:path*": "/projects",
  })
  expect(movedRedirects().every((r) => !r.permanent)).toBe(true)
})
