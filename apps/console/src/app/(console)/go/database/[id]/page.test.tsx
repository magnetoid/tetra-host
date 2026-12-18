import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { resetSampleStore } from "@/lib/api-server"
import { Redirected } from "@/test/navigation"

import GoToDatabase from "./page"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
})
afterEach(() => vi.unstubAllEnvs())

const go = (id: string) => GoToDatabase({ params: Promise.resolve({ id }) }).then(
  () => null,
  (error: unknown) => (error instanceof Redirected ? error.to : Promise.reject(error)),
)

it("old_database_address_finds_its_page", async () => {
  expect(await go("db-comments")).toBe("/projects/atlas-docs/databases/db-comments")
})

it("keeps the environment of a database outside production", async () => {
  const { api } = await import("@/lib/api-server")
  await api("/console/projects/atlas-docs/services/db-cache/move?env=production", {
    method: "POST", body: { environment: "atlas-docs:staging" },
  })
  expect(await go("db-cache")).toBe("/projects/atlas-docs/databases/db-cache?env=staging")
})

it("goes to Projects when the database isn't known", async () => {
  expect(await go("db-gone")).toBe("/projects")
})
