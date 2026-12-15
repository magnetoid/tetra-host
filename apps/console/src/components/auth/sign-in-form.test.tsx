import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { SignInForm } from "./sign-in-form"

const leaveFor = vi.hoisted(() => vi.fn())
vi.mock("@/lib/leave-for", () => ({ leaveFor }))

beforeEach(() => leaveFor.mockClear())

const answers = (...list: Response[]) => {
  const fetch = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async () => list.shift()!)
  vi.stubGlobal("fetch", fetch)
  return fetch
}
const sent = (fetch: ReturnType<typeof answers>, call: number) => JSON.parse(String(fetch.mock.calls[call][1].body))

async function fillIn(password = "a-long-password") {
  await userEvent.type(screen.getByLabelText("Email"), "owner@acme.example")
  await userEvent.type(screen.getByLabelText("Password"), password)
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }))
}

it("goes to the page that was asked for", async () => {
  const fetch = answers(new Response(null, { status: 204 }))
  render(<SignInForm next="/settings/plugins" />)
  expect(screen.queryByLabelText("Code")).not.toBeInTheDocument()
  await fillIn()
  expect(fetch.mock.calls[0][0]).toBe("/api/session")
  expect(sent(fetch, 0)).toEqual({ email: "owner@acme.example", password: "a-long-password" })
  expect(leaveFor).toHaveBeenCalledWith("/settings/plugins")
})

it("asks for the code only when the account needs one", async () => {
  const fetch = answers(
    Response.json({ needsCode: true, detail: "Enter the code from your authenticator app." }, { status: 401 }),
    Response.json({ detail: "Invalid two-factor code." }, { status: 401 }),
    new Response(null, { status: 204 }),
  )
  render(<SignInForm next="/projects" />)
  await fillIn()
  const code = await screen.findByLabelText("Code")
  expect(code).toHaveFocus()
  // Being asked is the next step, not a failure.
  expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  await userEvent.type(code, "000000{Enter}")
  expect(await screen.findByRole("alert")).toHaveTextContent("Invalid two-factor code.")
  await userEvent.clear(screen.getByLabelText("Code"))
  await userEvent.type(screen.getByLabelText("Code"), "123456{Enter}")
  expect(sent(fetch, 2)).toEqual({ email: "owner@acme.example", password: "a-long-password", code: "123456" })
  expect(leaveFor).toHaveBeenCalledWith("/projects")
})

it("shows why it failed and keeps the email", async () => {
  answers(Response.json({ detail: "Invalid credentials." }, { status: 401 }))
  render(<SignInForm next="/projects" />)
  await fillIn()
  expect(await screen.findByRole("alert")).toHaveTextContent("Invalid credentials.")
  expect(screen.getByLabelText("Email")).toHaveValue("owner@acme.example")
  expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled()
  expect(leaveFor).not.toHaveBeenCalled()
})

it("says so when the connection is gone", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")))
  render(<SignInForm next="/projects" />)
  await fillIn()
  expect(await screen.findByRole("alert")).toHaveTextContent("Check your connection and try again.")
})
