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
  // Full, so it is sent. Enter out of habit sends nothing more.
  await userEvent.type(code, "000000")
  expect(await screen.findByRole("alert")).toHaveTextContent("Invalid two-factor code.")
  await userEvent.keyboard("{Enter}")
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(screen.getByLabelText("Code")).toHaveValue("")
  expect(screen.getByLabelText("Code")).toHaveFocus()
  await userEvent.keyboard("123456")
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

const ASKS = () => Response.json({ needsCode: true }, { status: 401 })

it("takes a backup code instead, which isn't six digits", async () => {
  const fetch = answers(ASKS(), new Response(null, { status: 204 }))
  render(<SignInForm next="/projects" />)
  await fillIn()
  await userEvent.click(await screen.findByRole("button", { name: "Use a backup code" }))
  expect(screen.queryByLabelText("Code")).not.toBeInTheDocument()
  expect(screen.getByLabelText("Backup code")).toHaveFocus()
  await userEvent.type(screen.getByLabelText("Backup code"), "12345-67890{Enter}")
  expect(sent(fetch, 1)).toMatchObject({ code: "12345-67890" })
  expect(leaveFor).toHaveBeenCalledWith("/projects")
})

it("goes back from a backup code to the app's", async () => {
  answers(ASKS())
  render(<SignInForm next="/projects" />)
  await fillIn()
  await userEvent.click(await screen.findByRole("button", { name: "Use a backup code" }))
  await userEvent.click(screen.getByRole("button", { name: "Use the app's code" }))
  expect(screen.getByLabelText("Code")).toHaveFocus()
})

it("says so when a part of the code is missing, and sends nothing", async () => {
  const fetch = answers(ASKS())
  render(<SignInForm next="/projects" />)
  await fillIn()
  await userEvent.type(await screen.findByLabelText("Code"), "123{Enter}")
  expect(screen.getByRole("alert")).toHaveTextContent("The code has six digits.")
  expect(fetch).toHaveBeenCalledTimes(1)
})

it.each([
  ["pasted", () => userEvent.paste("12345-67890")],
  ["typed", () => userEvent.keyboard("12345-67890")],
])("keeps a backup code whole that is %s where the app's code goes", async (_, put) => {
  const fetch = answers(ASKS(), new Response(null, { status: 204 }))
  render(<SignInForm next="/projects" />)
  await fillIn()
  await userEvent.click(await screen.findByLabelText("Code"))
  await put()
  expect(await screen.findByLabelText("Backup code")).toHaveValue("12345-67890")
  expect(screen.getByLabelText("Backup code")).toHaveFocus()
  expect(fetch).toHaveBeenCalledTimes(1)
  await userEvent.keyboard("{Enter}")
  expect(sent(fetch, 1)).toMatchObject({ code: "12345-67890" })
})

it("starts again for another account, which may need no code", async () => {
  const fetch = answers(ASKS(), new Response(null, { status: 204 }))
  render(<SignInForm next="/projects" />)
  await fillIn()
  await userEvent.type(await screen.findByLabelText("Code"), "12")
  await userEvent.type(screen.getByLabelText("Email"), ".au")
  expect(screen.queryByLabelText("Code")).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }))
  expect(sent(fetch, 1)).toEqual({ email: "owner@acme.example.au", password: "a-long-password" })
})

it("asks for the code when there is none", async () => {
  const fetch = answers(ASKS())
  render(<SignInForm next="/projects" />)
  await fillIn()
  await screen.findByLabelText("Code")
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }))
  expect(screen.getByRole("alert")).toHaveTextContent("Enter the code.")
  expect(fetch).toHaveBeenCalledTimes(1)
})

it("keeps a code that wasn't the problem, and doesn't switch while it waits", async () => {
  let answer: (response: Response) => void = () => {}
  const fetch = vi.fn().mockResolvedValueOnce(ASKS()).mockReturnValueOnce(new Promise<Response>((done) => { answer = done }))
  vi.stubGlobal("fetch", fetch)
  render(<SignInForm next="/projects" />)
  await fillIn()
  await userEvent.type(await screen.findByLabelText("Code"), "123456")
  expect(screen.getByRole("button", { name: "Use a backup code" })).toBeDisabled()
  answer(Response.json({ detail: "The panel doesn't answer." }, { status: 503 }))
  expect(await screen.findByRole("alert")).toHaveTextContent("The panel doesn't answer.")
  expect(screen.getByLabelText("Code")).toHaveValue("123456")
})
