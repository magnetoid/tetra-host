import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { api, resetSampleStore } from "@/lib/api-server"
import { Redirected } from "@/test/navigation"

import GoToApp from "./page"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
})
afterEach(() => vi.unstubAllEnvs())

const go = (name: string, ...rest: string[]) => GoToApp({ params: Promise.resolve({ name, rest }) }).then(
  () => null,
  (error: unknown) => (error instanceof Redirected ? error.to : Promise.reject(error)),
)

// In the sample every app is called "web"; the first is the one of Harbor Cafe.
it.each([
  [[], "apps/web/overview"], [["deployments"], "apps/web/deployments"], [["env"], "apps/web/variables"], [["metrics"], "analytics?app=web"],
  [["errors"], "apps/web/overview"], [["compute"], "apps/web/overview"], [["constructor"], "apps/web/overview"],
])("an app's old page %j is at %s of its project", async (rest, there) => {
  expect(await go("web", ...rest)).toBe(`/projects/harbor-cafe/${there}`)
})

it("goes to Overview when Analytics is off", async () => {
  await api("/plugins/analytics", { method: "PUT", body: { enabled: false } })
  expect(await go("web", "metrics")).toBe("/projects/harbor-cafe/apps/web/overview")
})

it("goes to Projects when the app isn't known", async () => {
  expect(await go("gone", "metrics")).toBe("/projects")
})
