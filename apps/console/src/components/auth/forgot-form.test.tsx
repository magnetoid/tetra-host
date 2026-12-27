import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, it, vi } from "vitest"

import { ForgotForm } from "./forgot-form"

const SENT = "If this address has an account, a link is on its way. It works for one hour."
const answers = (response: () => Response) => {
  const fetch = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async () => response())
  vi.stubGlobal("fetch", fetch)
  return fetch
}
afterEach(() => vi.unstubAllGlobals())

it.each([200, 404, 429])("says the same for every address: %s", async (status) => {
  const fetch = answers(() => Response.json({ ok: true }, { status }))
  render(<ForgotForm />)
  await userEvent.type(screen.getByLabelText("Email"), " olive@harbor.example {Enter}")
  expect(await screen.findByText(SENT)).toBeInTheDocument()
  expect(fetch.mock.calls[0][0]).toBe("/api/session/forgot")
  expect(JSON.parse(String(fetch.mock.calls[0][1].body))).toEqual({ email: "olive@harbor.example" })
  expect(screen.queryByLabelText("Email")).not.toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Back to sign in" })).toHaveAttribute("href", "/auth/login")
})

it("still knows where the person was going once the link is sent", async () => {
  answers(() => Response.json({ ok: true }))
  render(<ForgotForm signIn="/auth/login?next=%2Fconnect" />)
  await userEvent.type(screen.getByLabelText("Email"), "olive@harbor.example{Enter}")
  expect(await screen.findByText(SENT)).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Back to sign in" })).toHaveAttribute("href", "/auth/login?next=%2Fconnect")
})

it("asks for an address before it sends anything", async () => {
  const fetch = answers(() => Response.json({ detail: "Enter your email address." }, { status: 400 }))
  render(<ForgotForm />)
  await userEvent.type(screen.getByLabelText("Email"), "olive{Enter}")
  expect(await screen.findByRole("alert")).toHaveTextContent("Enter your email address.")
  expect(fetch).toHaveBeenCalledTimes(1)
  expect(screen.queryByText(SENT)).not.toBeInTheDocument()
})

it("says so when the panel doesn't answer", async () => {
  answers(() => Response.json({ detail: "Down" }, { status: 503 }))
  render(<ForgotForm />)
  await userEvent.type(screen.getByLabelText("Email"), "olive@harbor.example{Enter}")
  expect(await screen.findByRole("alert")).toHaveTextContent("The server didn't answer. Try again in a moment.")
  expect(screen.getByLabelText("Email")).toHaveValue("olive@harbor.example")
})
