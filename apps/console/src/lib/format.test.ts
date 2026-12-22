import { expect, it } from "vitest"

import { ready } from "@/test/deployments"

import { formatDay, formatSeconds, formatUsd, versionName } from "./format"

it("writes days in UTC", () => {
  expect(formatDay("2026-12-14T23:59:00Z")).toBe("14 Dec")
  expect(formatDay("2026-12-14T00:01:00Z")).toBe("14 Dec")
})

it.each([[0.2, "under 1 second"], [1, "1 second"], [48, "48 seconds"], [59.6, "1 min"], [60, "1 min"], [125, "2 min 5 s"]])(
  "writes %s seconds as %s",
  (seconds, text) => expect(formatSeconds(seconds)).toBe(text),
)

it("names a version by what is known", () => {
  expect(versionName(ready("a", 1))).toBe("Change a")
  expect(versionName(ready("a", 1, { message: null, commit: "3ea7d58ffff" }))).toBe("3ea7d58")
  expect(versionName(ready("a", 1, { message: null, commit: "" }))).toBe("Imported version")
})

it.each([[0, "$0.00"], [1234.5, "$1,234.50"], [-0.25, "-$0.25"]])("writes %s dollars as %s", (amount, text) => {
  expect(formatUsd(amount)).toBe(text)
})
