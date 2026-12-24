import { expect, it } from "vitest"

import { movedRedirects } from "./moved"

it("keeps old addresses of this console working", () => {
  expect(Object.fromEntries(movedRedirects().map((r) => [r.source, r.destination]))).toEqual({
    // What comes after the ? goes along by itself.
    "/projects/:project/logs": "/projects/:project/activity",
    "/projects/:project/settings/storage": "/projects/:project/storage",
    "/account/security": "/account/profile",
    "/account/api-keys": "/account/profile",
  })
  expect(movedRedirects().every((r) => !r.permanent)).toBe(true)
})
