import { screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { ProjectDetail } from "@/contract/projects"
import { renderServer } from "@/test/render-server"

import { Card } from "./card"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => ({ value: "a-token" }) }),
  headers: async () => new Headers({ "x-tetra-path": "/projects/shop" }),
}))
afterEach(() => vi.unstubAllEnvs())

const show = (status: number) => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "x" }, { status })))
  vi.spyOn(console, "error").mockImplementation(() => {})
  return renderServer(
    <Card title="Visitors" segment="visitors" project={{ slug: "shop" } as ProjectDetail}>{() => <p>data</p>}</Card>,
  )
}

it("leads to the sign-in when the session has ended", async () => {
  await expect(show(401)).rejects.toThrow("Redirected to /auth/login?next=%2Fprojects%2Fshop")
})

it("says so for any other failure", async () => {
  await show(500)
  expect(screen.getByText("Visitors couldn't be loaded.")).toBeInTheDocument()
})
