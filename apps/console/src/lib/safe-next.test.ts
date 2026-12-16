import { expect, it } from "vitest"

import { safeNext } from "./safe-next"

it("keeps an address in this panel", () => {
  expect(safeNext("/settings/plugins?x=1")).toBe("/settings/plugins?x=1")
})

it.each([undefined, null, "", "projects", "https://a.example", "//a.example", "/\\a.example", "/\t/a.example", "/.//a.example", "/x/..//a.example", "/%2e//a.example", "/.\\\\a.example", "/auth/login", ["/a", "/b"]])(
  "leads to Projects instead of %j",
  (value) => expect(safeNext(value)).toBe("/projects"),
)
