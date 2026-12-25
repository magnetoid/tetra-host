import { beforeEach, expect, it, vi } from "vitest"

import type { ProjectDetail } from "@/contract/projects"

import { api, resetSampleStore } from "./api-server"
import { oldAppAddress } from "./old-app-address"

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
  return () => vi.unstubAllEnvs()
})
const project = (slug: string, env = "production") => api<ProjectDetail>(`/console/projects/${slug}?env=${env}`)
const HOME = "/projects/atlas-docs/apps"

it.each([
  ["deployments", {}, `${HOME}/web/deployments`],
  ["deployments", { app: "api", id: "d12" }, `${HOME}/api/deployments?id=d12`],
  ["variables", { app: "api" }, `${HOME}/api/variables`],
  ["domains", {}, `${HOME}/web/domains`],
  ["logs", {}, `${HOME}/web/logs`],
  ["logs", { app: "api", level: "error" }, `${HOME}/api/logs?level=error`],
  ["activity", { level: "error" }, `${HOME}/web/logs?level=error`],
  ["activity", { app: "api" }, `${HOME}/api/logs`],
  ["settings/git", {}, `${HOME}/web/settings/git`],
  ["settings/build", { app: "api" }, `${HOME}/api/settings/build`],
  ["settings/health-check", { app: "api" }, `${HOME}/api/settings/health-check`],
  ["settings/volumes", {}, `${HOME}/web/settings/volumes`],
])("%s %o is on the app's page", async (path, search, there) => {
  expect(oldAppAddress(path, await project("atlas-docs"), search)).toBe(there)
})

it("keeps the environment", async () => {
  expect(oldAppAddress("deployments", await project("atlas-docs", "staging"), { env: "staging", app: "api", id: "d12" }))
    .toBe(`${HOME}/api/deployments?env=staging&id=d12`)
})

it.each([
  ["activity", {}], ["activity", { view: "changes" }], ["activity", { view: "changes", app: "api" }],
  ["overview", { app: "api" }], ["analytics", { app: "api" }], ["dns", {}],
  ["settings", {}], ["settings/general", { app: "api" }], ["settings/backups", {}], ["nope", {}], ["constructor", {}],
])("%s %o stays with the project", async (path, search) => {
  expect(oldAppAddress(path, await project("atlas-docs"), search)).toBeNull()
})

it("opens the project where there is no app, and doesn't swap one that is gone for the main one", async () => {
  expect(oldAppAddress("deployments", await project("spring-campaign"), {})).toBe("/projects/spring-campaign/overview")
  expect(oldAppAddress("variables", await project("atlas-docs"), { app: "gone" })).toBe(`${HOME}/gone/variables`)
})
