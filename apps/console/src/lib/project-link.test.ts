import { expect, it } from "vitest"

import { appLink, projectLink } from "./project-link"

it("leaves out what is the default", () => {
  expect(projectLink("harbor-cafe", "logs")).toBe("/projects/harbor-cafe/logs")
  expect(projectLink("harbor-cafe", "logs", { env: "production" })).toBe("/projects/harbor-cafe/logs")
  expect(projectLink("atlas-docs", "logs", { app: "web", mainApp: "web" })).toBe("/projects/atlas-docs/logs")
})

it("keeps the environment, the app and the chosen deployment", () => {
  expect(projectLink("atlas-docs", "logs", { env: "staging", app: "api", mainApp: "web" })).toBe(
    "/projects/atlas-docs/logs?env=staging&app=api",
  )
  expect(projectLink("atlas-docs", "deployments", { id: "d4" })).toBe("/projects/atlas-docs/deployments?id=d4")
})

it("writes names that need it safely", () => {
  expect(projectLink("a/b", "logs", { env: "fix&go" })).toBe("/projects/a%2Fb/logs?env=fix%26go")
})

it("always names the app on its own page, the main one too", () => {
  expect(appLink("shop", "web", "variables")).toBe("/projects/shop/apps/web/variables")
  expect(appLink("shop", "api", "deployments", { env: "staging", id: "d1" })).toBe(
    "/projects/shop/apps/api/deployments?env=staging&id=d1",
  )
  expect(appLink("shop", "web", "logs", { env: "production", level: "error" })).toBe("/projects/shop/apps/web/logs?level=error")
  expect(appLink("a/b", "a b", "settings/git")).toBe("/projects/a%2Fb/apps/a%20b/settings/git")
})
