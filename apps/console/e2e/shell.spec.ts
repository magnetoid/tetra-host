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
