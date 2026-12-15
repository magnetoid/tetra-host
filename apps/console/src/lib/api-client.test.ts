import { expect, it, vi } from "vitest"

import { api } from "./api-client"

const leaveFor = vi.hoisted(() => vi.fn())
vi.mock("./leave-for", () => ({ leaveFor }))

it("leads to the sign-in, and back, when the session has ended", async () => {
  window.history.replaceState(null, "", "/settings/plugins?x=1")
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "Invalid session token." }, { status: 401 })))
  const settled = vi.fn()
  void api("/plugins").then(settled, settled)
  await vi.waitFor(() => expect(leaveFor).toHaveBeenCalledWith("/auth/login?next=%2Fsettings%2Fplugins%3Fx%3D1"))
  // The page is going away, so no message may flash up on it.
  expect(settled).not.toHaveBeenCalled()
})
