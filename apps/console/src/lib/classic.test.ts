import { expect, it } from "vitest"

import { classicRedirects, classicRewrites } from "./classic"

const CLASSIC = "http://127.0.0.1:8097"
const addresses = (url?: string) => Object.fromEntries(classicRedirects(url).map((r) => [r.source, r.destination]))

it("passes everything under /classic on to the classic dashboard", () => {
  expect(classicRewrites(CLASSIC)).toEqual([
    { source: "/classic", destination: `${CLASSIC}/classic` },
    { source: "/classic/:path*", destination: `${CLASSIC}/classic/:path*` },
    // Tabs that were open when this console took its place.
    { source: "/api/auth/logout", destination: `${CLASSIC}/classic/api/auth/logout` },
    { source: "/api/stream/:path*", destination: `${CLASSIC}/classic/api/stream/:path*` },
  ])
  expect(classicRewrites(undefined)).toEqual([])
})

it("sends old addresses to where they are now, also once the classic dashboard is gone", () => {
  expect(addresses()).toEqual({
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
  })
  expect(classicRedirects(undefined).every((r) => !r.permanent)).toBe(true)
})

it("sends nothing to the classic dashboard any more", () => {
  expect(Object.values(addresses(CLASSIC)).filter((to) => to.startsWith("/classic"))).toEqual([])
})

it("signs in here when single sign-on is started from the classic sign-in page", () => {
  // The way back checks what this console noted when the sign-in started.
  expect(addresses(CLASSIC)["/classic/auth/sso/:slug/login"]).toBe("/auth/sso/:slug/login")
})

it("signs in here, because the classic sign-in page can't ask for the code of two-step sign-in", () => {
  expect(addresses(CLASSIC)["/classic/auth/login"]).toBe("/auth/login")
  expect(addresses()["/classic/auth/login"]).toBeUndefined()
})
