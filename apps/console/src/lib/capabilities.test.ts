import { expect, it } from "vitest"

import type { Capabilities } from "@/contract/plugins"
import { MANIFESTS } from "@/sample/manifests"
import { resolveItems } from "@/sample/resolve"

import { findItem } from "./capabilities"

const capabilities = { items: resolveItems(MANIFESTS, new Set(["domains"]), "owner") } as Capabilities

it("finds an item by the last part of its address", () => {
  expect(findItem(capabilities, "project_settings", "health-check")?.label).toBe("Health check")
})

it("finds nothing for a plugin that is off", () => {
  expect(findItem(capabilities, "menu", "domains")).toBeUndefined()
})
