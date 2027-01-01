import { createServer, type Server } from "node:http"
import type { AddressInfo } from "node:net"

import { expect, PASSWORD, PLATFORM_ADMIN, signIn, test } from "./start"

const API = process.env.TETRA_TEST_API!

test("a new team registers, waits, and starts once it is approved", async ({ page, request }) => {
  const name = `Newcomers ${Date.now()}`
  await page.goto("/auth/login")
  await page.getByRole("link", { name: "Create an account" }).click()
  await page.getByLabel("Team name").fill(name)
  await page.getByLabel("Email").fill(`new-${Date.now()}@newcomers.example`)
  await page.getByLabel("Password").fill(PASSWORD)
  await page.getByRole("button", { name: "Create account" }).click()
  await expect(page.getByRole("heading", { name: "Your team is waiting for approval" })).toBeVisible()
  await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0)

  const { token } = await (await request.post(`${API}/auth/login`, { data: { email: PLATFORM_ADMIN, password: PASSWORD } })).json()
  const headers = { Authorization: `Bearer ${token}` }
  const teams = (await (await request.get(`${API}/tenants`, { headers })).json()) as { name: string; slug: string }[]
  const { slug } = teams.find((t) => t.name === name)!
  expect((await request.post(`${API}/tenants/${slug}/approve`, { headers })).ok()).toBe(true)
  await page.getByRole("button", { name: "Check again" }).click()
  await expect(page.getByRole("heading", { level: 1, name: "Projects" })).toBeVisible()
})

test("an invitation works once", async ({ page, browser, team }) => {
  await page.goto("/settings/members")
  await signIn(page, team.owner)
  // The sign-in page has an Email too.
  await expect(page.getByRole("heading", { name: "Invite someone" })).toBeVisible()
  await page.getByLabel("Email", { exact: true }).fill(`kim@${team.slug}.example`)
  await page.getByRole("button", { name: "Make an invitation link" }).click()
  const link = await page.getByRole("alertdialog").getByText(/accept-invite/).innerText()

  const elsewhere = await browser.newContext()
  const kim = await elsewhere.newPage()
  await kim.goto(link)
  await expect(kim.getByRole("heading", { name: "Join Acme" })).toBeVisible()
  await kim.getByLabel("Your name").fill("Kim New")
  await kim.getByLabel("Password").fill(PASSWORD)
  await kim.getByRole("button", { name: "Join the team" }).click()
  await expect(kim).toHaveURL("/projects")
  await expect(kim.getByRole("button", { name: /Kim New/ })).toBeVisible()
  await kim.goto(link)
  await expect(kim.getByRole("heading", { name: "This invitation can't be used" })).toBeVisible()
  await elsewhere.close()
})

test("an owner sees who signed in, a member only their own", async ({ page, browser, team }) => {
  const elsewhere = await browser.newContext()
  const max = await elsewhere.newPage()
  await max.goto("/activity")
  await signIn(max, team.member)
  await page.goto("/activity")
  await signIn(page, team.owner)

  const signedIn = (on: typeof page, name: string) =>
    on.getByRole("main").getByRole("listitem").filter({ hasText: `${name} signed in (` })
  await expect(signedIn(page, "Max Member").first()).toBeVisible()
  await expect(signedIn(page, "Olive Owner").first()).toBeVisible()
  await max.reload()
  await expect(signedIn(max, "Max Member").first()).toBeVisible()
  await expect(signedIn(max, "Olive Owner")).toHaveCount(0)
  await elsewhere.close()
})

test("a platform admin makes an account and its owner starts in it", async ({ page, browser }) => {
  const mark = Date.now()
  const [name, ana, max] = [`Harbor Café ${mark}`, `ana@harbor-${mark}.example`, `max@harbor-${mark}.example`]
  await page.goto("/admin/accounts")
  await signIn(page, PLATFORM_ADMIN)
  await page.getByRole("button", { name: "New account" }).click()
  const form = page.getByRole("alertdialog", { name: "New account" })
  await form.getByLabel("Name").fill(name)
  await form.getByLabel("Owner's email").fill(PLATFORM_ADMIN)
  await form.getByRole("button", { name: "Make account" }).click()
  await expect(form.getByRole("alert")).toHaveText("That email already belongs to somebody in another account.")
  await form.getByLabel("Owner's email").fill(ana)
  await form.getByRole("button", { name: "Make account" }).click()
  const shown = page.getByRole("alertdialog", { name: `Send this link to ${ana}` })
  const link = await shown.getByText(/accept-invite/).innerText()
  expect(link).toMatch(/^http:\/\/localhost:3101\/auth\/accept-invite\?token=/)
  await shown.getByRole("button", { name: "Done" }).click()
  const rows = page.getByRole("table", { name: "Accounts" }).getByRole("row")
  // The refusal left nothing behind.
  await expect(rows.filter({ hasText: name })).toHaveCount(1)
  await expect(rows.filter({ hasText: name })).toContainText("No owner yet")

  const elsewhere = await browser.newContext()
  const owner = await elsewhere.newPage()
  await owner.goto(link)
  await expect(owner.getByRole("heading", { name: `Join ${name}` })).toBeVisible()
  await owner.getByLabel("Your name").fill("Ana New")
  await owner.getByLabel("Password").fill(PASSWORD)
  await owner.getByRole("button", { name: "Join the team" }).click()
  await expect(owner).toHaveURL("/projects")

  await owner.goto("/settings/members")
  await owner.getByLabel("Email", { exact: true }).fill(max)
  await owner.getByRole("button", { name: "Make an invitation link" }).click()
  const token = new URL(await owner.getByRole("alertdialog").getByText(/accept-invite/).innerText()).searchParams.get("token")
  const joined = await owner.request.post(`${API}/auth/accept-invite`, { data: { token, full_name: "Max New", password: PASSWORD } })
  expect(joined.ok(), await joined.text()).toBe(true)
  await owner.getByRole("button", { name: "Done" }).click()
  await owner.getByLabel("Role of Max New").selectOption("owner")
  const asked = owner.getByRole("alertdialog", { name: "Make Max New an owner?" })
  await expect(asked).toContainText(`Max New can then do everything in ${name}, also remove other owners.`)
  await asked.getByRole("button", { name: "Make owner" }).click()
  await expect(owner.getByText("Max New is now owner.")).toBeVisible()
  await owner.goto("/activity")
  await expect(owner.getByText("made this account")).toBeVisible()
  await owner.goto("/admin/accounts")
  await expect(owner.getByText("Only platform admins can open this page.")).toBeVisible()
  await elsewhere.close()

  await page.getByRole("link", { name }).click()
  await expect(page).toHaveURL(`/admin/accounts/harbor-cafe-${mark}`)
  const owners = page.getByRole("region", { name: "Owner", exact: true })
  await expect(owners.getByText("Ana New")).toBeVisible()
  await expect(owners.getByText("Max New")).toBeVisible()
  await expect(page.getByRole("region", { name: "Use", exact: true })).toContainText("Mailboxes")
})

test.describe("single sign-on", () => {
  let provider: Server
  let issuer = ""

  /** Plays an identity provider where everybody is already signed in as Ida. */
  test.beforeAll(async () => {
    provider = createServer((asked, answer) => {
      const url = new URL(asked.url!, issuer)
      const json = (body: object) => answer.setHeader("Content-Type", "application/json").end(JSON.stringify(body))
      if (url.pathname === "/.well-known/openid-configuration") {
        return json({ authorization_endpoint: `${issuer}/authorize`, token_endpoint: `${issuer}/token`, userinfo_endpoint: `${issuer}/userinfo` })
      }
      if (url.pathname === "/token") return json({ access_token: "made-up" })
      if (url.pathname === "/userinfo") return json({ email: "ida@people.example", email_verified: true, name: "Ida Provider" })
      const back = new URL(url.searchParams.get("redirect_uri")!)
      back.searchParams.set("code", "made-up")
      back.searchParams.set("state", url.searchParams.get("state")!)
      answer.writeHead(302, { Location: back.href }).end()
    })
    await new Promise<void>((ready) => provider.listen(0, "127.0.0.1", ready))
    issuer = `http://127.0.0.1:${(provider.address() as AddressInfo).port}`
  })
  test.afterAll(() => void provider.close())

  test("an owner sets it up, and somebody new signs in with it", async ({ page, browser, team }) => {
    await page.goto("/settings/members")
    await signIn(page, team.owner)
    await page.getByRole("button", { name: "Set up single sign-on" }).click()
    await expect(page.getByText("http://localhost:3101/auth/sso/callback")).toBeVisible()
    await page.getByLabel("Issuer").fill(issuer)
    await page.getByLabel("Client ID").fill("tetra")
    await page.getByLabel("Client secret").fill("made-up")
    await page.getByRole("switch", { name: "People can sign in this way" }).click()
    await page.getByRole("button", { name: "Save single sign-on" }).click()
    await expect(page.getByText(`http://localhost:3101/auth/sso/${team.slug}/login`)).toBeVisible()

    const elsewhere = await browser.newContext()
    const ida = await elsewhere.newPage()
    let wayBack = ""
    ida.on("request", (r) => { if (r.url().includes("/auth/sso/callback?")) wayBack = r.url() })
    await ida.goto(`/auth/sso/${team.slug}/login`)
    await expect(ida).toHaveURL("/projects")
    await expect(ida.getByRole("button", { name: /Ida Provider/ })).toBeVisible()

    // The same way back in another browser signs nobody in.
    const other = await (await browser.newContext()).newPage()
    await other.goto(wayBack)
    await expect(other).toHaveURL("/auth/login?sso=expired")
    await expect(other.getByRole("main").getByRole("alert")).toContainText("started in another browser")
    await other.getByRole("button", { name: "Use single sign-on" }).click()
    await other.getByLabel("Team's short name").fill("no-such-team")
    await other.getByRole("button", { name: "Continue" }).click()
    await expect(other).toHaveURL("/auth/login?sso=unavailable")
    await other.context().close()
    await elsewhere.close()
  })
})
