import { beforeEach, expect, it, vi } from "vitest"

import { ApiError, UnreachableError } from "@/lib/errors"
import { newsFromGitHub } from "@/lib/github-news"

import { GET as callback } from "./callback/route"
import { GET as setup } from "./setup/route"

const send = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-server", () => ({ send }))
beforeEach(() => void send.mockReset())

async function back(route: typeof setup, query: string) {
  const answer = await route(new Request(`http://127.0.0.1:3100/auth/github/x?${query}`))
  expect(answer.status).toBe(303)
  expect(answer.headers.get("Cache-Control")).toBe("no-store")
  return answer.headers.get("Location")
}

it("finishes the setup and says so", async () => {
  expect(await back(setup, "code=c1&state=s1")).toBe("/admin/github?github=set-up")
  expect(send).toHaveBeenCalledWith("/admin/github/setup/finish", { method: "POST", body: { code: "c1", state: "s1" } })
})

it("finishes a connection and goes back to where it was started", async () => {
  send.mockResolvedValue({ backTo: "/new/project?project=shop", install: "", nothing: false })
  expect(await back(callback, "code=c&state=s&installation_id=5")).toBe("/new/project?project=shop&github=connected")
  send.mockResolvedValue({ backTo: "", install: "", nothing: true })
  expect(await back(callback, "code=c&state=s")).toBe("/settings/github?github=nothing")
})

it("goes on to GitHub to choose repositories, and nowhere else", async () => {
  const install = "https://github.com/apps/panel/installations/new?state=s2"
  send.mockResolvedValue({ backTo: "", install, nothing: false })
  expect(await back(callback, "code=c&state=s")).toBe(install)
  for (const wrong of ["https://github.com.evil.example/x", "https://evil.example/", "//evil.example"]) {
    send.mockResolvedValue({ backTo: "", install: wrong, nothing: false })
    expect(await back(callback, "code=c&state=s")).toBe("/settings/github?github=failed")
  }
  send.mockResolvedValue({ backTo: "//evil.example/x", install: "", nothing: false })
  expect(await back(callback, "code=c&state=s")).not.toContain("evil")
})

it("asks the backend nothing when there is nothing to finish", async () => {
  expect(await back(callback, "setup_action=request")).toBe("/settings/github?github=asked")
  expect(await back(callback, "error=access_denied&state=s")).toBe("/settings/github?github=cancelled")
  expect(await back(setup, "state=s")).toBe("/admin/github?github=cancelled")
  expect(send).not.toHaveBeenCalled()
})

it.each([
  [new ApiError(400, { detail: "x" }), "/settings/github?github=expired"],
  [new ApiError(403, { detail: "x" }), "/settings/github?github=not-allowed"],
  [new ApiError(409, { detail: "x" }), "/settings/github?github=failed"],
  [new ApiError(502, { detail: "x" }), "/settings/github?github=away"],
  [new UnreachableError(), "/settings/github?github=away"],
  [new ApiError(401, { detail: "x" }), "/auth/login?next=%2Fsettings%2Fgithub"],
])("says what went wrong: %s", async (error, to) => {
  send.mockRejectedValue(error)
  expect(await back(callback, "code=c&state=s")).toBe(to)
})

it("shows only texts of its own", () => {
  expect(newsFromGitHub("connected")?.text).toBe("GitHub is connected.")
  for (const code of ["<b>Pay here</b>", "constructor", "", null]) expect(newsFromGitHub(code)).toBeNull()
})
