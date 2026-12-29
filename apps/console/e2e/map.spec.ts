import type { Page } from "@playwright/test"

import { expect, test } from "./start"

const OVERVIEW = "/projects/harbor-cafe/overview"
const MAP = `${OVERVIEW}?view=map`
const map = (page: Page) => page.getByRole("region", { name: "Map" })
const card = (page: Page, name: string) => map(page).getByRole("link", { name: new RegExp(`^${name}, `) })
const panel = (page: Page, name: string) => page.getByRole("complementary", { name })
const saved = (page: Page, method: string) =>
  page.waitForResponse((r) => r.request().method() === method && r.url().includes("/map/places") && r.ok())

test("a card that is dragged stays there, and Tidy up and Undo go for all of them", async ({ page }) => {
  await page.goto(MAP)
  const web = card(page, "web")
  await expect(web).toBeVisible()
  const [before, other] = [(await web.boundingBox())!, (await card(page, "database").boundingBox())!]
  const kept = saved(page, "PUT")
  await page.mouse.move(before.x + 100, before.y + 70)
  await page.mouse.down()
  await page.mouse.move(before.x + 100, before.y - 50, { steps: 8 })
  await page.mouse.up()
  await kept
  // Letting go doesn't open the card, and nothing else moved.
  await expect(page).toHaveURL(MAP)
  const moved = (await web.boundingBox())!
  expect(Math.abs(moved.y - (before.y - 120))).toBeLessThan(21)
  expect((await card(page, "database").boundingBox())!.y).toBeCloseTo(other.y, 0)

  const distance = async () => (await card(page, "database").boundingBox())!.y - (await web.boundingBox())!.y
  const apart = await distance()
  await page.reload()
  await expect(web).toBeVisible()
  expect(await distance()).toBeCloseTo(apart, 0)

  await map(page).getByRole("button", { name: "Tidy up" }).click()
  await expect(page.getByText("The map is tidied up for everybody.")).toBeVisible()
  await expect.poll(distance).toBeCloseTo(0, 0)
  await page.getByRole("button", { name: "Undo" }).click()
  await expect.poll(distance).toBeCloseTo(apart, 0)
})

test("a service opens beside the map, and Escape closes it", async ({ page }) => {
  await page.goto(MAP)
  await card(page, "web").click()
  await expect(panel(page, "web")).toBeVisible()
  await expect(page).toHaveURL(/open=app%3Aweb/)
  await panel(page, "web").getByRole("link", { name: "Variables" }).click()
  await expect(page).toHaveURL(/tab=variables/)
  const inside = await map(page).boundingBox()
  const box = (await card(page, "web").boundingBox())!
  expect(box.x).toBeGreaterThanOrEqual(inside!.x)

  await page.reload()
  await expect(panel(page, "web").getByText("DATABASE_URL")).toBeVisible()
  await panel(page, "web").getByRole("link", { name: "Logs" }).click()
  await panel(page, "web").getByRole("button", { name: "Full screen" }).click()
  await page.keyboard.press("Escape")
  await expect(panel(page, "web").getByRole("button", { name: "Full screen" })).toHaveAttribute("aria-pressed", "false")
  await panel(page, "web").getByRole("link", { name: "Variables" }).click()
  await expect(panel(page, "web").getByText("DATABASE_URL")).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(panel(page, "web")).toHaveCount(0)
  await expect(card(page, "web")).toBeFocused()

  // The arrow says which variables it is about.
  await expect(map(page).getByText("DATABASE_URL")).toBeVisible()
})

test("a deployment from a card shows its log beside the map", async ({ page }) => {
  await page.goto(MAP)
  await card(page, "web").click({ button: "right" })
  await page.getByRole("menuitem", { name: "Deploy" }).click()
  await expect(page).toHaveURL(/overview\?open=app%3Aweb&tab=deployments&id=/)
  await expect(panel(page, "web").getByRole("heading", { name: "Winter drinks" })).toBeVisible()
})

test("what was typed in the panel outlives a look at the news", async ({ page }) => {
  await page.goto(`${OVERVIEW}?open=app:web&tab=settings/git`)
  const branch = panel(page, "web").getByLabel("Branch to deploy")
  await branch.fill("next")
  // Coming back to the window reads the page again at once.
  const read = page.waitForResponse((r) => r.url().includes("_rsc") && r.url().includes("/overview"))
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")))
  await (await read).finished()
  await expect(branch).toHaveValue("next")
})

test("the keyboard goes from card to card, moves one and opens one", async ({ page }) => {
  await page.goto(MAP)
  await card(page, "web").focus()
  await page.keyboard.press("ArrowRight")
  await expect(card(page, "database")).toBeFocused()
  await page.keyboard.press("ArrowLeft")
  await map(page).getByRole("button", { name: "Actions for web" }).focus()
  await page.keyboard.press("Enter")
  await page.getByRole("menuitem", { name: "Move", exact: true }).press("Enter")
  await expect(card(page, "web")).toBeFocused()
  const kept = saved(page, "PUT")
  await page.keyboard.press("ArrowDown")
  await page.keyboard.press("Enter")
  await kept
  await expect(page).toHaveURL(MAP)
  await page.keyboard.press("Enter")
  await expect(panel(page, "web")).toBeVisible()
})

test("a question from a card's menu gives the keyboard back to the card", async ({ page }) => {
  await page.goto(MAP)
  const web = card(page, "web")
  await map(page).getByRole("button", { name: "Actions for web" }).press("Enter")
  await page.getByRole("menuitem", { name: "Stop", exact: true }).press("Enter")
  await expect(page.getByRole("alertdialog", { name: "Stop web?" })).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(page.getByRole("alertdialog")).toHaveCount(0)
  await expect(web).toBeFocused()
})

test("the list comes first, the map is remembered, and on a phone the panel covers it", async ({ browser, baseURL }) => {
  const context = await browser.newContext({
    baseURL, viewport: { width: 375, height: 800 }, reducedMotion: "reduce",
    userAgent: "Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Mobile Safari/537.36",
  })
  const page = await context.newPage()
  await page.goto(OVERVIEW)
  await expect(page.getByRole("region", { name: "Services" })).toBeVisible()
  await page.getByRole("link", { name: "Map" }).click()
  await card(page, "web").click()
  await expect(panel(page, "web")).toBeVisible()
  await expect(card(page, "web")).toBeHidden()
  await panel(page, "web").getByRole("button", { name: "Close" }).click()
  await expect(card(page, "web")).toBeVisible()
  await page.goto(OVERVIEW)
  await expect(map(page)).toBeVisible()
  await context.close()
})

test("Activity lists the newest changes on the map", async ({ page }) => {
  await page.goto(MAP)
  await map(page).getByRole("button", { name: "Activity" }).click()
  await expect(map(page).getByRole("region", { name: "Activity" }).getByRole("listitem")).toHaveCount(10)
})
