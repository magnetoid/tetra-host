import { expect, it } from "vitest"

import { classicRedirects, classicRewrites } from "./classic"

const CLASSIC = "http://127.0.0.1:8097"

it("passes everything under /classic on to the classic dashboard", () => {
  expect(classicRewrites(CLASSIC)).toEqual([
    { source: "/classic", destination: `${CLASSIC}/classic` },
    { source: "/classic/:path*", destination: `${CLASSIC}/classic/:path*` },
    // Tabs that were open when this console took its place, and monitors.
    { source: "/api/auth/logout", destination: `${CLASSIC}/classic/api/auth/logout` },
    { source: "/api/stream/:path*", destination: `${CLASSIC}/classic/api/stream/:path*` },
    { source: "/api/health", destination: `${CLASSIC}/classic/api/health` },
  ])
})

it("sends old addresses to where they are now", () => {
  const to = Object.fromEntries(classicRedirects(CLASSIC).map((r) => [r.source, r]))
  // In e-mails and at identity providers.
  expect(to["/auth/accept-invite"].destination).toBe("/classic/auth/accept-invite")
  expect(to["/auth/sso/:path*"].destination).toBe("/classic/auth/sso/:path*")
  // A domain's mail has its own tab here.
  expect(to["/domains/:name/mail"]).toBeUndefined()
  expect(to["/domains/:name/:path*"]).toBeUndefined()
  expect(to["/dns/:path*"]).toEqual({ source: "/dns/:path*", destination: "/domains", permanent: false })
  // This console has these itself.
  for (const own of ["", "projects", "domains", "activity", "usage", "settings", "admin", "new", "auth/login", "api"]) {
    expect(to[`/${own}`] ?? to[`/${own}/:path*`], own).toBeUndefined()
  }
})

it("does nothing without a classic dashboard", () => {
  expect([classicRewrites(undefined), classicRedirects(undefined)]).toEqual([[], []])
})

it("databases_and_apps_are_no_longer_classic", () => {
  const to = Object.fromEntries(classicRedirects(CLASSIC).map((r) => [r.source, r.destination]))
  for (const gone of ["databases", "apps", "dashboard", "deploys", "logs"]) {
    expect(to[`/${gone}/:path*`] ?? "", gone).not.toMatch(/^\/classic/)
  }
  expect(to["/databases"]).toBe("/projects")
  expect(to["/databases/:id"]).toBe("/go/database/:id")
  expect(to["/apps"]).toBe("/new/template")
  // Its own pages, such as metrics and errors, have no place here yet.
  expect(to["/apps/:project/:path*"]).toBe("/classic/apps/:project/:path*")
  expect(to["/dashboard/:path*"]).toBe("/projects")
  expect(to["/deploys/:path*"]).toBe("/projects")
  expect(to["/logs/:path*"]).toBe("/projects")
})

it("mail_is_no_longer_classic", () => {
  const to = Object.fromEntries(classicRedirects(CLASSIC).map((r) => [r.source, r]))
  expect(to["/mail"]).toEqual({ source: "/mail", destination: "/domains", permanent: false })
  expect(to["/mail/:path*"]).toEqual({ source: "/mail/:path*", destination: "/domains", permanent: false })
  expect(to["/domains/:name/mail"]).toBeUndefined()
})

it("platform admin is no longer classic", () => {
  const to = Object.fromEntries(classicRedirects(CLASSIC).map((r) => [r.source, r.destination]))
  expect(to).toMatchObject({
    "/super-admin/:path*": "/admin",
    "/tenants/:path*": "/admin/teams",
    "/plans/:path*": "/admin/plans",
    "/credits/:path*": "/admin/ai-credits",
    "/audit/:path*": "/admin/audit-log",
  })
})
