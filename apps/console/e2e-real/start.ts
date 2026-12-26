import { expect, test as base, type APIRequestContext, type Page } from "@playwright/test"

const API = process.env.TETRA_TEST_API!
/** Everybody's password. Made up for each run. */
export const PASSWORD = process.env.TETRA_TEST_PASSWORD!
export const PLATFORM_ADMIN = "platform@tetra.example"

export type Team = { slug: string; owner: string; member: string }

async function call<T>(request: APIRequestContext, path: string, data: object, token = ""): Promise<T> {
  const answer = await request.post(API + path, { data, headers: token ? { Authorization: `Bearer ${token}` } : {} })
  expect(answer.ok(), `${path}: ${await answer.text()}`).toBe(true)
  return (await answer.json()) as T
}

const tokenOf = async (request: APIRequestContext, email: string) =>
  (await call<{ token: string }>(request, "/auth/login", { email, password: PASSWORD })).token

let teams = 0

/** A team of its own for each test, so that no test sees what another one switched. */
export const test = base.extend<{ team: Team }>({
  team: async ({ request }, provide) => {
    const slug = `team-${++teams}-${Date.now()}`
    const [owner, member] = [`owner@${slug}.example`, `member@${slug}.example`]
    const platform = await tokenOf(request, PLATFORM_ADMIN)
    await call(request, "/tenants", { name: "Acme", slug }, platform)
    await call(request, "/tenant-admins", { tenant_slug: slug, email: owner, full_name: "Olive Owner", password: PASSWORD }, platform)
    const ownerToken = await tokenOf(request, owner)
    const invite = await call<{ token: string }>(request, "/team/invites", { email: member, role: "member" }, ownerToken)
    await call(request, "/auth/accept-invite", { token: invite.token, full_name: "Max Member", password: PASSWORD })
    await provide({ slug, owner, member })
  },
})

/** How many apps a new team may have. Tests run one after another: put it back to 1. */
export async function appsInFreePlan(request: APIRequestContext, count: number) {
  const headers = { Authorization: `Bearer ${await tokenOf(request, PLATFORM_ADMIN)}` }
  const plans = (await (await request.get(`${API}/plans`, { headers })).json()) as { id: string; key: string }[]
  const free = plans.find((plan) => plan.key === "free")!
  const answer = await request.patch(`${API}/plans/${free.id}`, { headers, data: { max_apps: count, cpu_millicores: 500 * count, mem_mb: 512 * count } })
  expect(answer.ok(), await answer.text()).toBe(true)
}

/** Switches a plugin for every team. Tests run one after another: put it back. */
export async function switchEverywhere(request: APIRequestContext, plugin: string, enabled: boolean) {
  const headers = { Authorization: `Bearer ${await tokenOf(request, PLATFORM_ADMIN)}` }
  const answer = await request.put(`${API}/admin/plugins/${plugin}`, { headers, data: { enabled } })
  expect(answer.ok(), await answer.text()).toBe(true)
}

export async function signIn(page: Page, email: string, password = PASSWORD) {
  if (!new URL(page.url(), "http://x").pathname.startsWith("/auth/")) await page.goto("/auth/login")
  await page.getByLabel("Email").fill(email)
  await page.getByLabel("Password").fill(password)
  await page.getByRole("button", { name: "Sign in" }).click()
}

export { expect }
