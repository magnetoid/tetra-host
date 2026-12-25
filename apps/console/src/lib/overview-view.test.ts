import { expect, it } from "vitest"

import { overviewView } from "./overview-view"

const PHONE = "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Mobile Safari/537.36"
const COMPUTER = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"

it.each([
  ["list", "map", COMPUTER, "list"],
  ["map", "list", PHONE, "map"],
  [undefined, "list", COMPUTER, "list"],
  [undefined, "map", PHONE, "map"],
  [undefined, undefined, PHONE, "list"],
  [undefined, undefined, COMPUTER, "map"],
  ["nonsense", "list", COMPUTER, "list"],
  ["nonsense", "nonsense", COMPUTER, "map"],
  [undefined, undefined, null, "map"],
])("asked %s, remembered %s, with %s: %s", (asked, remembered, browser, view) => {
  expect(overviewView(asked, remembered, browser)).toBe(view)
})
