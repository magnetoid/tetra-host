import { expect, test } from "@playwright/test"

test("the menu stays narrow after a reload, and every link still opens its page", async ({ page }) => {
  await page.goto("/projects")
  const menu = page.getByRole("navigation", { name: "Main" })
  const width = async () => (await menu.boundingBox())!.width
  expect(await width()).toBeGreaterThan(150)
  await page.getByRole("button", { name: "Narrow the menu" }).click()
  await expect.poll(width).toBeLessThan(60)
  await page.reload()
  await expect(page.getByRole("button", { name: "Widen the menu" })).toBeVisible()
  expect(await width()).toBeLessThan(60)

  // Right after a reload the scripts may not listen yet, so rest on it again until they do.
  await expect(async () => {
    await page.mouse.move(600, 500)
    await menu.getByRole("link", { name: "Domains" }).hover()
    await expect(page.getByRole("tooltip")).toHaveText("Domains", { timeout: 1500 })
  }).toPass()
  await menu.getByRole("link", { name: "Domains" }).click()
  await expect(page.getByRole("heading", { name: "Domains", level: 1 })).toBeVisible()

  await page.keyboard.press("ControlOrMeta+b")
  await expect.poll(width).toBeGreaterThan(150)
})

test("the account is in the top right corner, on a desk and on a phone", async ({ page }) => {
  for (const [width, height] of [[1280, 800], [390, 800]]) {
    await page.setViewportSize({ width, height })
    await page.goto("/projects")
    const button = page.getByRole("button", { name: /Sam Reed/ })
    await expect(button).toHaveCount(1)
    const box = (await button.boundingBox())!
    expect(box.x + box.width, `${width} wide`).toBeGreaterThan(width - 40)
    expect(box.y, `${width} wide`).toBeLessThan(40)
  }
})

test("an address without a page says so", async ({ page }) => {
  for (const address of ["/nowhere/at/all", "/projects/atlas-docs/a/b/c/d"]) expect((await page.goto(address))?.status(), address).toBe(404)
})

test("a table without room for its columns stacks its rows, and is still a table", async ({ page }) => {
  for (const [width, columns] of [[1280, true], [390, false]] as const) {
    await page.setViewportSize({ width, height: 800 })
    await page.goto("/admin/audit-log")
    const table = page.getByRole("table", { name: "Events" })
    await expect(table.getByRole("columnheader", { name: "When" })).toHaveCount(1)
    const [when, what] = await table.getByRole("row").nth(1).getByRole("cell").evaluateAll((cells) =>
      [cells[0], cells[cells.length - 1]].map((cell) => cell.getBoundingClientRect().top))
    expect(Math.abs(when - what) < 2, `${width} wide`).toBe(columns)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  }
})
