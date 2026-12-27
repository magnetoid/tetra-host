import { screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import ConsoleLayout from "@/app/(console)/layout"
import DocPage from "@/app/docs/[slug]/page"
import DocsPage from "@/app/docs/page"
import StatusPage from "@/app/status/page"
import { TeamClosed } from "@/components/shell/team-closed"
import type { Capabilities } from "@/contract/plugins"
import { api, resetSampleStore } from "@/lib/api-server"
import { DOCS } from "@/lib/docs"
import { renderServer } from "@/test/render-server"

import AcceptInvitePage from "./accept-invite/page"
import ForgotPage from "./forgot/page"
import SignInPage from "./login/page"
import RegisterPage from "./register/page"

vi.mock("next/navigation", async () => ({
  ...(await import("@/test/navigation")).mock, notFound: () => { throw new Error("not found") },
}))
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => ({ value: "a-token" }) }), headers: async () => new Headers() }))
const leaveFor = vi.hoisted(() => vi.fn())
vi.mock("@/lib/leave-for", () => ({ leaveFor }))

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  resetSampleStore()
})
afterEach(() => vi.unstubAllEnvs())

const answers = (response: () => Response) => {
  const fetch = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async () => response())
  vi.stubGlobal("fetch", fetch)
  return fetch
}

it("makes an account, and keeps what was typed when that fails", async () => {
  await renderServer(<RegisterPage />)
  expect(screen.getByLabelText("Team name")).toHaveFocus()
  await userEvent.type(screen.getByLabelText("Team name"), "Acme")
  await userEvent.type(screen.getByLabelText("Email"), "olive@acme.example")
  await userEvent.type(screen.getByLabelText("Password"), "a-long-password")
  answers(() => Response.json({ detail: "Try again later." }, { status: 429 }))
  await userEvent.click(screen.getByRole("button", { name: "Create account" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("Try again later.")
  expect(screen.getByLabelText("Team name")).toHaveValue("Acme")
  expect(leaveFor).not.toHaveBeenCalled()
  const fetch = answers(() => new Response(null, { status: 204 }))
  await userEvent.click(screen.getByRole("button", { name: "Create account" }))
  expect(fetch.mock.calls[0][0]).toBe("/api/session/register")
  expect(JSON.parse(String(fetch.mock.calls[0][1].body))).toEqual({ org_name: "Acme", email: "olive@acme.example", password: "a-long-password" })
  expect(leaveFor).toHaveBeenCalledWith("/projects")
})

const invitation = async (token?: string) =>
  renderServer(await AcceptInvitePage({ searchParams: Promise.resolve({ token }) }))

it("shows whose invitation it is and joins the team", async () => {
  await invitation("sample-i-lee")
  expect(screen.getByRole("heading", { name: "Join Northlight Studio" })).toBeInTheDocument()
  expect(screen.getByText(/You are invited as a member/)).toBeInTheDocument()
  expect(screen.getByLabelText("Email")).toHaveValue("lee@northlight.example")
  expect(screen.getByLabelText("Email")).toHaveAttribute("readonly")
  const fetch = answers(() => new Response(null, { status: 204 }))
  await userEvent.type(screen.getByLabelText("Your name"), "Lee")
  await userEvent.type(screen.getByLabelText("Password"), "a-long-password{Enter}")
  expect(fetch.mock.calls[0][0]).toBe("/api/session/invite")
  expect(JSON.parse(String(fetch.mock.calls[0][1].body))).toMatchObject({ token: "sample-i-lee", full_name: "Lee", password: "a-long-password" })
})

it.each([["owner", "an owner"], ["admin", "an admin"], ["member", "a member"]])("says what an invitation makes you: %s", async (role, words) => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  answers(() => Response.json({ tenant_name: "Harbor Cafe", email: "olive@harbor.example", role }))
  await invitation("a-token")
  expect(screen.getByText(`You are invited as ${words}. Choose your name and a password.`)).toBeInTheDocument()
})

it.each([undefined, "used-already"])("says so when an invitation can't be used: %s", async (token) => {
  await invitation(token)
  expect(screen.getByRole("heading", { name: "This invitation can't be used" })).toBeInTheDocument()
  expect(screen.queryByLabelText("Password")).not.toBeInTheDocument()
})

it.each([
  [true, () => Response.json({ forgot: true })],
  [false, () => Response.json({ forgot: false })],
  [false, () => Response.json({ detail: "Not Found" }, { status: 404 })],
  [false, () => { throw new TypeError("fetch failed") }],
])("offers a way back from a forgotten password only when email is set up: %s", async (offered, response) => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  const fetch = answers(response)
  await renderServer(await SignInPage({ searchParams: Promise.resolve({}) }))
  expect(String(fetch.mock.calls[0][0])).toMatch(/\/auth\/ways$/)
  const link = screen.queryByRole("link", { name: "Forgot your password?" })
  if (offered) expect(link).toHaveAttribute("href", "/auth/forgot")
  else expect(link).not.toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument()
})

it("has pages for asking for a link and for using it", async () => {
  await renderServer(await ForgotPage({ searchParams: Promise.resolve({}) }))
  expect(screen.getByRole("heading", { name: "Forgot your password?" })).toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Send the link" })).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Back to sign in" })).toHaveAttribute("href", "/auth/login")
})

it("remembers where the person was going when they forgot their password", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  answers(() => Response.json({ forgot: true }))
  const next = "/connect?client_id=x&state=y"
  const { unmount } = await renderServer(await SignInPage({ searchParams: Promise.resolve({ next }) }))
  expect(screen.getByRole("link", { name: "Forgot your password?" }))
    .toHaveAttribute("href", "/auth/forgot?next=%2Fconnect%3Fclient_id%3Dx%26state%3Dy")
  unmount()
  await renderServer(await ForgotPage({ searchParams: Promise.resolve({ next }) }))
  expect(screen.getByRole("link", { name: "Back to sign in" }))
    .toHaveAttribute("href", "/auth/login?next=%2Fconnect%3Fclient_id%3Dx%26state%3Dy")
})

it("leads back to nowhere outside the panel", async () => {
  await renderServer(await ForgotPage({ searchParams: Promise.resolve({ next: "https://evil.example/connect" }) }))
  expect(screen.getByRole("link", { name: "Back to sign in" })).toHaveAttribute("href", "/auth/login")
})

it("offers every way to sign in", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  answers(() => Response.json({ forgot: false }))
  await renderServer(await SignInPage({ searchParams: Promise.resolve({ sso: "not-allowed" }) }))
  expect(screen.getByRole("alert")).toHaveTextContent("This team doesn't accept your account.")
  expect(screen.getByRole("link", { name: "Create an account" })).toHaveAttribute("href", "/auth/register")
  await userEvent.click(screen.getByRole("button", { name: "Use single sign-on" }))
  await userEvent.type(screen.getByLabelText("Team's short name"), " Acme {Enter}")
  expect(leaveFor).toHaveBeenCalledWith("/auth/sso/acme/login")
})

it("remembers through a provider where the person was going", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  answers(() => Response.json({ forgot: true }))
  await renderServer(await SignInPage({ searchParams: Promise.resolve({ next: "/connect?client_id=x" }) }))
  await userEvent.click(screen.getByRole("button", { name: "Use single sign-on" }))
  await userEvent.type(screen.getByLabelText("Team's short name"), "acme{Enter}")
  expect(leaveFor).toHaveBeenCalledWith("/auth/sso/acme/login?next=%2Fconnect%3Fclient_id%3Dx")
})

it("shows a team that isn't approved why, instead of the panel", async () => {
  const { team, person } = await api<Capabilities>("/meta/capabilities")
  const { rerender } = await renderServer(<TeamClosed team={{ ...team, status: "pending" }} person={person} />)
  expect(screen.getByRole("heading", { name: "Your team is waiting for approval" })).toBeInTheDocument()
  answers(() => new Response(null, { status: 204 }))
  await userEvent.click(screen.getByRole("button", { name: "Sign out" }))
  expect(leaveFor).toHaveBeenCalledWith("/auth/login")
  rerender(<TeamClosed team={{ ...team, status: "suspended" }} person={person} />)
  expect(screen.getByRole("heading", { name: "Your team is suspended" })).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Check again" })).not.toBeInTheDocument()
})

it.each([["owner", "pending", false], ["member", "suspended", false], ["owner", "active", true], ["platform_admin", "suspended", true]])(
  "%s of a team that is %s sees the panel: %s", async (role, status, sees) => {
    const capabilities = await api<Capabilities>("/meta/capabilities")
    vi.stubEnv("TETRA_SAMPLE_DATA", "")
    answers(() => Response.json({ ...capabilities, team: { ...capabilities.team, status }, person: { ...capabilities.person, role } }))
    await renderServer(await ConsoleLayout({ children: <p>The panel</p> }))
    expect(screen.queryByText("The panel") !== null).toBe(sees)
  },
)

it("shows the platform's state to everybody, without the reasons", async () => {
  await renderServer(await StatusPage())
  expect(screen.getByText("Some parts are slow or failing")).toBeInTheDocument()
  expect(screen.getAllByRole("listitem")).toHaveLength(4)
  expect(screen.queryByText(/No answer in 10 seconds/)).not.toBeInTheDocument()
})

it("doesn't claim that all is well when nothing answers", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")))
  await renderServer(await StatusPage())
  expect(screen.getByRole("alert")).toHaveTextContent("The platform doesn't answer right now")
})

it("has every page of the docs", async () => {
  const { unmount } = await renderServer(<DocsPage />)
  expect(screen.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(DOCS.map((d) => `/docs/${d.slug}`))
  unmount()
  await renderServer(await DocPage({ params: Promise.resolve({ slug: "getting-started" }) }))
  expect(screen.getByRole("heading", { level: 1, name: "Getting started" })).toBeInTheDocument()
  expect(screen.getByText("pnpm console:dev")).toBeInTheDocument()
  await expect(DocPage({ params: Promise.resolve({ slug: "gone" }) })).rejects.toThrow("not found")
})
