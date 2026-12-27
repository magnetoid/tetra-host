import { expect, it } from "vitest"

import { appAddress } from "./leave-for"

const HERE = "https://console.example/connect?x=1"

it.each([
  ["https://claude.ai/back?code=a%2Bb", "https://claude.ai/back?code=a%2Bb"],
  ["http://localhost:5/callback?code=c", "http://localhost:5/callback?code=c"],
  ["http://127.0.0.1:5/callback", "http://127.0.0.1:5/callback"],
  ["http://[::1]:5/callback", "http://[::1]:5/callback"],
  ["/account/ai-apps", "https://console.example/account/ai-apps"],
])("goes to %s", (address, to) => expect(appAddress(address, HERE)).toBe(to))

it("goes to its own pages without https, as on this computer", () => {
  expect(appAddress("/account/ai-apps", "http://10.0.0.5:3100/connect")).toBe("http://10.0.0.5:3100/account/ai-apps")
})

it.each(["javascript:alert(1)", " JavaScript:alert(1)", "data:text/html,x", "http://evil.example/", "http://localhost.evil.example/", "claude://x", "https://", "blob:https://console.example/x"])(
  "never goes to %s", (address) => expect(() => appAddress(address, HERE)).toThrow(),
)
