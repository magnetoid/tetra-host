import { expect, it } from "vitest"

import type { Place, PluginManifest, Role } from "@/contract/plugins"

import { MANIFESTS } from "./manifests"
import { dependentsOf, resolveItems } from "./resolve"

const labels = (off: string[], place: Place, role: Role = "owner") =>
  resolveItems(MANIFESTS, new Set(off), role)[place].map((i) => i.label)

it("builds the menu in order", () => {
  expect(labels([], "menu")).toEqual(["Projects", "Domains", "Activity", "Usage", "Settings"])
})

it("builds the tabs in order", () => {
  expect(labels([], "project_tabs")).toEqual([
    "Overview", "Deployments", "Logs", "Analytics", "Domains", "Variables", "Settings",
  ])
})

it("removes everything a switched-off plugin adds", () => {
  expect(labels(["domains"], "menu")).not.toContain("Domains")
  expect(labels(["domains"], "project_tabs")).not.toContain("Domains")
})

it("treats a plugin as off when one it needs is off", () => {
  expect(labels([], "new_items")).toContain("Mailbox")
  expect(labels(["domains"], "new_items")).not.toContain("Mailbox")
})

it("never switches core off", () => {
  expect(labels(["core"], "menu")).toContain("Projects")
})

it("hides an item from a role it isn't for", () => {
  const manifest: PluginManifest = {
    key: "demo", version: "1", label: "Demo", description: "", requires: [], audience: "team", core: false,
    contributes: { team_settings: [{ id: "demo.secrets", label: "Secrets", order: 1, roles: ["owner"] }] },
  }
  const seenBy = (role: Role) => resolveItems([manifest], new Set(), role).team_settings.length
  expect(seenBy("owner")).toBe(1)
  expect(seenBy("member")).toBe(0)
})

it("keeps plugins for platform admins from everyone else", () => {
  const manifest: PluginManifest = {
    key: "demo", version: "1", label: "Demo", description: "", requires: [], audience: "platform_admin", core: false,
    contributes: { admin_sections: [{ id: "demo.plans", label: "Plans", order: 1 }] },
  }
  expect(resolveItems([manifest], new Set(), "owner").admin_sections).toEqual([])
  expect(resolveItems([manifest], new Set(), "platform_admin").admin_sections).toHaveLength(1)
})

it("names what depends on a plugin", () => {
  expect(dependentsOf("domains", MANIFESTS, new Set()).map((m) => m.key)).toEqual(["mail"])
  expect(dependentsOf("domains", MANIFESTS, new Set(["mail"]))).toEqual([])
})
