import { expect, it } from "vitest"

import { projectLink } from "./project-link"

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
