import type { Page } from "@playwright/test"

import { expect, test } from "./start"

const DEPLOYMENTS = "/projects/harbor-cafe/apps/web/deployments"
const chosen = (page: Page) => page.getByRole("region", { name: "Chosen deployment" }).getByRole("heading", { level: 2 })
const deploy = async (page: Page) =>
  expect((await page.request.post("/api/proxy/console/projects/harbor-cafe/deploy", { data: { env: "production", app: "web" } })).ok()).toBe(true)

// The first visit compiles it, which takes longer than a page waits for it.
test.beforeEach(async ({ request }) => expect((await request.get("/api/awake")).ok()).toBe(true))

test("the deployment that is read stays, also where it is scrolled to, when a newer one starts", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 700 })
  await page.clock.install()
  await page.goto(DEPLOYMENTS)
  await expect(page).toHaveURL(/\?id=/)
  const [read, address] = [await chosen(page).textContent(), page.url()]
  await page.evaluate(() => scrollTo(0, 400))
  const at = await page.evaluate(() => scrollY)
  expect(at).toBeGreaterThan(100)
  const before = await page.getByRole("list", { name: "Deployments" }).getByRole("listitem").count()
  await deploy(page)
  await page.clock.runFor(31_000)
  await expect(page.getByRole("list", { name: "Deployments" }).getByRole("listitem")).toHaveCount(before + 1)
  await expect(chosen(page)).toHaveText(read!)
  expect(page.url()).toBe(address)
  expect(await page.evaluate(() => scrollY)).toBeGreaterThan(100)
})

test("a page stays while the panel doesn't answer, with what was typed", async ({ page }) => {
  await page.clock.install()
  await page.goto("/projects")
  const find = page.getByRole("textbox").or(page.getByRole("searchbox")).first()
  await find.fill("harbor")
  await page.route("**/api/awake", (route) => route.abort())
  await page.route((url) => url.searchParams.has("_rsc"), (route) => route.abort())
  await page.clock.runFor(65_000)
  await expect(find).toHaveValue("harbor")
  await expect(page).toHaveURL(/\/projects$/)
})

test("beside the map the panel isn't built anew when it is read again", async ({ page }) => {
  await page.clock.install()
  await page.goto("/projects/harbor-cafe/overview?view=map&open=app:web")
  await page.getByRole("complementary", { name: "web" }).getByRole("link", { name: "Deployments", exact: true }).click()
  await expect(chosen(page)).toBeVisible()
  await expect(page).toHaveURL(/[?&]id=/)
  await chosen(page).evaluate((heading) => heading.setAttribute("data-same", ""))
  const rows = page.getByRole("list", { name: "Deployments" }).getByRole("listitem")
  const before = await rows.count()
  await deploy(page)
  await page.clock.runFor(31_000)
  await expect(rows).toHaveCount(before + 1)
  await expect(chosen(page)).toHaveAttribute("data-same", "")
})
