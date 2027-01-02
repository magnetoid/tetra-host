import { describe, expect, it } from "vitest"

import type { Service } from "@/contract/projects"
import { app, buildFailed, database, now } from "@/test/services"

import { actionsFor, offWhile } from "./service-actions"

const owner = { preview: false, mayChange: true, databases: true, mayDeploy: true }
const member = { preview: false, mayChange: false, databases: true, mayDeploy: true }
const inPreview = { preview: true, mayChange: true, databases: true, mayDeploy: true }

describe("what an owner can do with an app from Git", () => {
  it.each<[string, Partial<Service>, string[]]>([
    ["runs", {}, ["deploy", "restart", "stop", "remove"]],
    ["runs an old version, because the new one failed", { problems: [buildFailed()] }, ["deploy", "restart", "stop", "remove"]],
    ["has a part that stopped with an error", { problems: [now("mailer stopped with an error")] }, ["deploy", "restart", "stop", "remove"]],
    ["keeps crashing", { state: "stopped", crashing: true, problems: [now("Keeps crashing")] }, ["deploy", "restart", "stop", "remove"]],
    ["keeps crashing until its new version is there", { state: "stopped", crashing: true, busy: "deploying" }, ["deploy", "restart", "stop", "remove"]],
    ["stands still", { state: "stopped", problems: [now("Stands still since its backup")] }, ["deploy", "restart", "stop", "remove"]],
    ["is stopped", { state: "stopped" }, ["deploy", "start", "remove"]],
    ["is stopped after a new version failed", { state: "stopped", problems: [buildFailed({ still: null })] }, ["deploy", "start", "remove"]],
    ["can't be checked", { state: "unknown" }, ["deploy", "restart", "stop", "start", "remove"]],
    ["was never live", { state: "stopped", everRan: false }, ["deploy", "remove"]],
    ["was never live and can't be checked", { state: "unknown", everRan: false }, ["deploy", "remove"]],
    ["is being deployed", { busy: "deploying" }, ["deploy", "restart", "stop", "remove"]],
  ])("that %s", (_, how, can) => {
    expect(actionsFor(app(how), owner)).toEqual(can)
  })
})

it("has no Deploy for what isn't from Git", () => {
  expect(actionsFor(app({ origin: "template" }), owner)).toEqual(["restart", "stop", "remove"])
  expect(actionsFor(app({ origin: "imported", state: "stopped" }), owner)).toEqual(["start", "remove"])
  expect(actionsFor(database(), owner)).toEqual(["restart", "stop", "remove"])
})

it("leaves members with Deploy", () => {
  expect(actionsFor(app(), member)).toEqual(["deploy"])
  expect(actionsFor(app({ origin: "template" }), member)).toEqual([])
  expect(actionsFor(database(), member)).toEqual([])
})

it("only deploys a preview, whoever asks", () => {
  expect(actionsFor(app(), inPreview)).toEqual(["deploy"])
  expect(actionsFor(app({ state: "stopped" }), { ...inPreview, mayChange: false })).toEqual(["deploy"])
})

it("does nothing with a database while the Databases plugin is off", () => {
  expect(actionsFor(database(), { ...owner, databases: false })).toEqual([])
  expect(actionsFor(app(), { ...owner, databases: false })).toHaveLength(4)
})

it("says why they are off", () => {
  expect(offWhile(app())).toBeNull()
  expect(offWhile(app({ busy: "deploying" }))).toBe("Off until its deployment has ended.")
  expect(offWhile(app({ busy: "restoring" }))).toBe("Off until its data is restored.")
  expect(offWhile(database({ busy: "starting" }))).toBe("Off until it has started.")
})
