import { expect, it } from "vitest"

import { isSameOrigin } from "./same-origin"

const from = (headers: Record<string, string>) =>
  isSameOrigin(new Request("http://127.0.0.1:3100/api/session", { method: "POST", headers }))

it("goes by what the browser says about the sender", () => {
  expect(from({ "Sec-Fetch-Site": "same-origin" })).toBe(true)
  expect(from({ "Sec-Fetch-Site": "same-site" })).toBe(false)
  expect(from({ "Sec-Fetch-Site": "cross-site" })).toBe(false)
})

it("compares addresses when an older browser doesn't say", () => {
  const Host = "panel.example"
  expect(from({ Host, Origin: "https://panel.example" })).toBe(true)
  expect(from({ Host, Origin: "https://shop.panel.example" })).toBe(false)
  expect(from({ Host, Origin: "null" })).toBe(false)
})

it("goes by the address the person used when a proxy in front changed it", () => {
  const headers = { Host: "127.0.0.1:3100", "X-Forwarded-Host": "panel.example" }
  expect(from({ ...headers, Origin: "https://panel.example" })).toBe(true)
  expect(from({ ...headers, Origin: "https://shop.panel.example" })).toBe(false)
})

it("lets callers that aren't browsers through", () => {
  expect(from({})).toBe(true)
})
