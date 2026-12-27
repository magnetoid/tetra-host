import { render, screen } from "@testing-library/react"
import { StrictMode } from "react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { ResetForm } from "./reset-form"

const GONE = "This link doesn't work any more. Ask for a new one."
const answers = (response: () => Response) => {
  const fetch = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async () => response())
  vi.stubGlobal("fetch", fetch)
  return fetch
}
beforeEach(() => window.history.replaceState(null, "", "/auth/reset#tok-123"))
afterEach(() => vi.unstubAllGlobals())

async function type(first: string, second = first) {
  await userEvent.type(await screen.findByLabelText("New password"), first)
  await userEvent.type(screen.getByLabelText("The same password again"), `${second}{Enter}`)
}

it("takes the token from the address and removes it from there", async () => {
  const fetch = answers(() => Response.json({ ok: true }))
  render(<ResetForm />)
  await type("a-brand-new-password")
  expect(window.location.hash).toBe("")
  expect(window.location.pathname).toBe("/auth/reset")
  expect(fetch.mock.calls[0][0]).toBe("/api/session/reset")
  expect(JSON.parse(String(fetch.mock.calls[0][1].body))).toEqual({ token: "tok-123", password: "a-brand-new-password" })
  expect(await screen.findByText("Your password is changed.")).toBeInTheDocument()
  expect(screen.getByText(/your API keys and the connections of your AI apps/)).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/auth/login")
  expect(screen.queryByLabelText("New password")).not.toBeInTheDocument()
})

it("asks for the same password twice", async () => {
  const fetch = answers(() => Response.json({ ok: true }))
  render(<ResetForm />)
  await type("a-brand-new-password", "a-brand-new-passwerd")
  expect(await screen.findByRole("alert")).toHaveTextContent("The two passwords aren't the same.")
  expect(fetch).not.toHaveBeenCalled()
})

it("asks for a password that is long enough", async () => {
  const fetch = answers(() => Response.json({ ok: true }))
  render(<ResetForm />)
  await type("short")
  expect(await screen.findByRole("alert")).toHaveTextContent("Use at least 10 characters for the password.")
  expect(fetch).not.toHaveBeenCalled()
})

it("shows the backend's words, and where to ask for a new link", async () => {
  answers(() => Response.json({ detail: GONE }, { status: 400 }))
  render(<ResetForm />)
  await type("a-brand-new-password")
  expect(await screen.findByRole("alert")).toHaveTextContent(GONE)
  expect(screen.getByRole("link", { name: "Ask for a new link" })).toHaveAttribute("href", "/auth/forgot")
})

it("without a token it leads to asking again", async () => {
  window.history.replaceState(null, "", "/auth/reset")
  render(<ResetForm />)
  expect(await screen.findByText(GONE)).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Ask for a new link" })).toHaveAttribute("href", "/auth/forgot")
  expect(screen.queryByLabelText("New password")).not.toBeInTheDocument()
})

it("keeps the token when its effect runs twice, as in development", async () => {
  const fetch = answers(() => Response.json({ ok: true }))
  render(<StrictMode><ResetForm /></StrictMode>)
  await type("a-brand-new-password")
  expect(JSON.parse(String(fetch.mock.calls[0][1].body)).token).toBe("tok-123")
  expect(window.location.hash).toBe("")
})
