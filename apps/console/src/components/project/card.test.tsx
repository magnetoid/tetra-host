import { screen } from "@testing-library/react"
import { beforeEach, expect, it, vi } from "vitest"

import type { ProjectDetail } from "@/contract/projects"
import { ApiError } from "@/lib/errors"
import { Redirected } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { Card } from "./card"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api }))

beforeEach(() => void vi.spyOn(console, "error").mockImplementation(() => {}))

const show = () =>
  renderServer(
    <Card title="Visitors" segment="visitors" project={{ slug: "shop" } as ProjectDetail}>{() => <p>data</p>}</Card>,
  )

it("leads to the sign-in when the session has ended", async () => {
  api.mockRejectedValue(new Redirected("/auth/login"))
  await expect(show()).rejects.toThrow("Redirected to /auth/login")
})

it("names the main app only when there are more", async () => {
  api.mockResolvedValue({})
  const about = (...names: string[]) => renderServer(
    <Card
      title="Visitors" segment="visitors" ofMainApp
      project={{ slug: "shop", mainApp: "web", services: names.map((name) => ({ kind: name === "db" ? "database" : "app", name })) } as ProjectDetail}
    >{() => <p>data</p>}</Card>,
  )
  const { unmount } = await about("web", "db")
  expect(screen.queryByText("web")).not.toBeInTheDocument()
  unmount()
  await about("web", "api")
  expect(screen.getByText("web")).toBeInTheDocument()
  expect(screen.getByRole("heading", { name: "Visitors" })).toBeInTheDocument()
})

it("says so for any other failure", async () => {
  api.mockRejectedValue(new ApiError(500, null))
  await show()
  expect(screen.getByText("Visitors couldn't be loaded.")).toBeInTheDocument()
})
