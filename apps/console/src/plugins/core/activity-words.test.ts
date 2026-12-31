import { expect, it } from "vitest"

import { describe as say } from "./activity-words"

const TEAM = "0f9b1f0e-8a53-4b0e-9a34-0c7e5a4a1d11"
const said = (action: string, target: string, details = "") =>
  say({ id: "1", actor: "ada@northlight.example", action, target, details, at: "2026-12-31T10:00:00Z", through: "" }, "northlight")

it("says a change in a sentence", () => {
  expect(said("deploy.rollback", "northlight/atlas-docs-api")).toBe("rolled atlas-docs-api back")
  expect(said("dns.setting", "harbor-cafe.example", "ssl: strict")).toBe("changed a setting of harbor-cafe.example: ssl: strict")
})

it("says where from somebody signed in, while that is kept", () => {
  expect(said("auth.sign_in", "ada@northlight.example", "password, 203.0.113.7")).toBe("signed in (password, 203.0.113.7)")
  expect(said("auth.sign_in", "ada@northlight.example")).toBe("signed in")
})

it("names the project of a job, or none when it is the team's", () => {
  expect(said("cron.create", `${TEAM}/shop`, "nightly, 0 3 * * *")).toBe("added a cron job in shop: nightly, 0 3 * * *")
  expect(said("cron.delete", TEAM, "nightly")).toBe("deleted the cron job nightly")
})

it("keeps what people typed as they typed it", () => {
  expect(said("ai.create", `${TEAM}/shop`, "bot $& {t}, $5 a month")).toBe("made an AI key in shop: bot $& {t}, $5 a month")
})

it("spells out what it has no sentence for", () => {
  expect(said("monitor.create", "Front")).toBe("monitor create Front")
})
