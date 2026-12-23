import { expect, test, type Page } from "@playwright/test"

/** How long everything that is animating right now takes, in milliseconds. */
const durations = (page: Page) =>
  page.evaluate(() => document.getAnimations().map((a) => Number(a.effect?.getComputedTiming().duration ?? 0)))

async function openNewMenu(page: Page) {
  await page.goto("/projects")
  await page.getByRole("button", { name: "+ New" }).click()
  await expect(page.getByRole("menu")).toBeVisible()
}

test.describe("with motion", () => {
  test.use({ contextOptions: { reducedMotion: "no-preference" } })

  test("a menu eases in, and the mark of the open page slides over", async ({ page }) => {
    await openNewMenu(page)
    expect((await durations(page)).some((ms) => ms >= 100)).toBe(true)
    await page.keyboard.press("Escape")
    await expect(page.getByRole("menu")).toHaveCount(0)

    // The slide is over in a moment, so a watcher notes that it happened.
    await page.evaluate(() => {
      new MutationObserver(() => { document.body.dataset.slid = "" })
        .observe(document.body, { attributes: true, subtree: true, attributeFilter: ["data-sliding"] })
    })
    const main = page.getByRole("navigation", { name: "Main" })
    await main.getByRole("link", { name: "Domains" }).click()
    await expect(page.locator("body[data-slid]")).toHaveCount(1)
    // And it lets go again, so the link shows its own mark.
    await expect(page.locator("[data-sliding]")).toHaveCount(0)
    await expect(main.getByRole("link", { name: "Domains" })).toHaveAttribute("aria-current", "page")
  })
})

test("nothing moves for people who asked their system for less motion", async ({ page }) => {
  await openNewMenu(page)
  expect((await durations(page)).every((ms) => ms < 1)).toBe(true)
  await page.keyboard.press("Escape")
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Domains" }).click()
  await expect(page.getByRole("heading", { name: "Domains", level: 1 })).toBeVisible()
  expect(await page.locator("[data-sliding]").count()).toBe(0)
  expect((await durations(page)).every((ms) => ms < 1)).toBe(true)
})
