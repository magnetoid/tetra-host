import { expect, it } from "vitest"

import { PLACES, type Item, type Place, type PluginManifest, type Role } from "@/contract/plugins"

import { MANIFESTS } from "./manifests"
import { PAIR } from "./pair"
import { dependentsOf, isOn, resolveItems } from "./resolve"

const labels = (off: string[], place: Place, role: Role = "owner") =>
  resolveItems(MANIFESTS, new Set(off), role)[place].map((i) => i.label)

/** A plugin that adds one item. */
const demo = (place: Place, item: Partial<Item>, audience: PluginManifest["audience"] = "team"): PluginManifest => ({
  ...MANIFESTS[0],
  key: "demo",
  core: false,
  audience,
  contributes: {
    ...(Object.fromEntries(PLACES.map((p) => [p, []])) as unknown as PluginManifest["contributes"]),
    [place]: [{ id: "demo.item", label: "Item", order: 1, description: "", roles: [], for_git_apps: false, ...item }],
  },
})

it("builds the menu in order", () => {
  expect(labels([], "menu")).toEqual(["Projects", "Marketplace", "Domains", "Analytics", "Activity", "Usage", "Settings"])
})

it("builds the tabs in order", () => {
  expect(labels([], "project_tabs")).toEqual([
    "Overview", "Activity", "Analytics", "DNS", "Mail", "Storage", "Security", "Settings",
  ])
  expect(labels([], "app_tabs")).toEqual(["Overview", "Deployments", "Logs", "Domains", "Variables", "Settings"])
})

it("leaves somebody who was given only some projects what is marked for them", () => {
  const items = resolveItems(MANIFESTS, new Set(), "member", new Set(), true)
  expect(items.menu.map((i) => i.label)).toEqual(["Projects"])
  expect(items.project_tabs.map((i) => i.label)).toEqual(["Overview", "Analytics", "Mail"])
  expect(items.new_items).toEqual([])
})

it("removes everything a switched-off plugin adds", () => {
  expect(labels(["analytics"], "menu")).not.toContain("Analytics")
  expect(labels(["analytics"], "project_tabs")).not.toContain("Analytics")
})

it("treats a plugin as off when one it needs is off", () => {
  expect(isOn(PAIR[1], PAIR, new Set())).toBe(true)
  expect(isOn(PAIR[1], PAIR, new Set(["stock"]))).toBe(false)
})

it("never switches core off", () => {
  expect(labels(["core"], "menu")).toContain("Projects")
  expect(labels(["domains", "mail"], "project_tabs")).toEqual(labels([], "project_tabs"))
})

it("hides an item from a role it isn't for", () => {
  const manifest = demo("team_settings", { roles: ["owner"] })
  const seenBy = (role: Role) => resolveItems([manifest], new Set(), role).team_settings.length
  expect(seenBy("owner")).toBe(1)
  expect(seenBy("member")).toBe(0)
})

it("keeps plugins for platform admins from everyone else", () => {
  const manifest = demo("admin_sections", {}, "platform_admin")
  expect(resolveItems([manifest], new Set(), "owner").admin_sections).toEqual([])
  expect(resolveItems([manifest], new Set(), "platform_admin").admin_sections).toHaveLength(1)
})

it("keeps platform admin to platform admins, whatever their team switched off", () => {
  const manifest = demo("admin_sections", {})
  const seenBy = (role: Role, off: string[] = [], everywhere: string[] = []) =>
    resolveItems([manifest], new Set([...off, ...everywhere]), role, new Set(everywhere)).admin_sections.length
  expect(seenBy("owner")).toBe(0)
  expect(seenBy("platform_admin", ["demo"])).toBe(1)
  expect(seenBy("platform_admin", [], ["demo"])).toBe(0)
})

it("names what depends on a plugin", () => {
  expect(dependentsOf("stock", PAIR, new Set()).map((m) => m.key)).toEqual(["shop"])
  expect(dependentsOf("stock", PAIR, new Set(["shop"]))).toEqual([])
})
