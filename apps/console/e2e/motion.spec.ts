import { expect, test, type Page } from "@playwright/test"

/** How long each animation of the menu took, in milliseconds. Noted as they start, because they are over in a moment. */
const durations = (page: Page) =>
  page.evaluate(() => (document.body.dataset.took ?? "").split(" ").filter(Boolean).map(Number))

/** The same for whatever is animating anywhere right now. */
const running = (page: Page) =>
  page.evaluate(() => document.getAnimations().map((a) => Number(a.effect?.getComputedTiming().duration ?? 0)))

async function openNewMenu(page: Page) {
  await page.goto("/projects")
  await page.evaluate(() => {
    document.addEventListener("animationstart", ({ target }) => {
      if (!(target instanceof Element) || !target.closest("[role=menu]")) return
      // From its style: on a busy machine the animation itself can be gone before this runs.
      const took = getComputedStyle(target).animationDuration.split(",").map((t) => parseFloat(t) * (t.trim().endsWith("ms") ? 1 : 1000))
      document.body.dataset.took = [document.body.dataset.took ?? "", ...took].join(" ")
    })
  })
  await page.getByRole("button", { name: "+ New" }).click()
  await expect(page.getByRole("menu")).toBeVisible()
}

test.describe("with motion", () => {
  test.use({ contextOptions: { reducedMotion: "no-preference" } })

  test("a menu eases in, and the mark of the open page slides over", async ({ page }) => {
    await openNewMenu(page)
    await expect.poll(async () => (await durations(page)).some((ms) => ms >= 100)).toBe(true)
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
  // The menu's animation still starts, but it is over at once.
  await expect.poll(async () => (await durations(page)).length).toBeGreaterThan(0)
  expect((await durations(page)).every((ms) => ms < 1)).toBe(true)
  await page.keyboard.press("Escape")
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Domains" }).click()
  await expect(page.getByRole("heading", { name: "Domains", level: 1 })).toBeVisible()
  expect(await page.locator("[data-sliding]").count()).toBe(0)
  expect((await running(page)).every((ms) => ms < 1)).toBe(true)
})
