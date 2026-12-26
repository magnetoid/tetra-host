import { expect, it } from "vitest"

import { overviewView } from "./overview-view"

it.each([
  ["list", "map", "list"],
  ["map", "list", "map"],
  [undefined, "map", "map"],
  [undefined, undefined, "list"],
  ["nonsense", "map", "map"],
  ["nonsense", "nonsense", "list"],
])("asked %s, remembered %s: %s", (asked, remembered, view) => {
  expect(overviewView(asked, remembered)).toBe(view)
})
