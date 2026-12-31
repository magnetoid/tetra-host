import { expectGood } from "./good"
import { expect, test } from "./start"

test("an app is found, looked at and installed, by keyboard alone", async ({ page }) => {
  await page.goto("/projects/harbor-cafe/overview")
  await page.getByRole("button", { name: "+ New service" }).press("Enter")
  await page.getByRole("menuitem", { name: /App from the marketplace/ }).press("Enter")
  await expect(page).toHaveURL("/marketplace?project=harbor-cafe")
  await page.getByLabel("Search apps").pressSequentially("press word")
  await expect(page).toHaveURL("/marketplace?project=harbor-cafe&search=press+word")
  await page.getByRole("link", { name: "WordPress", exact: true }).press("Enter")
  await expect(page.getByRole("heading", { level: 1, name: "WordPress" })).toBeVisible()

  // Back opens the same list.
  await page.goBack()
  await expect(page.getByLabel("Search apps")).toHaveValue("press word")
  await page.getByRole("link", { name: "WordPress", exact: true }).press("Enter")

  await page.getByRole("radio", { name: "With MariaDB, recommended" }).focus()
  await page.keyboard.press("ArrowDown")
  await expect(page.getByRole("radio", { name: "With MySQL" })).toBeChecked()
  await expect(page.getByText("MySQL 8")).toBeVisible()
  await expectGood(page)
  await page.getByLabel("Name", { exact: true }).fill("cafe-site")
  await page.getByRole("button", { name: "Install" }).press("Enter")
  await expect(page).toHaveURL("/projects/harbor-cafe/overview")
  await expect(page.getByRole("link", { name: "cafe-site", exact: true })).toBeVisible()
})

test("Marketplace in the menu shows all apps again after a search", async ({ page }) => {
  await page.goto("/marketplace")
  const box = page.getByLabel("Search apps")
  await box.pressSequentially("blog ")
  await page.getByRole("button", { name: "Websites" }).click()
  await expect(page).toHaveURL("/marketplace?search=blog&category=Websites")
  await expect(box).toHaveValue("blog ")
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Marketplace" }).click()
  await expect(page).toHaveURL("/marketplace")
  await expect(box).toHaveValue("")
  await expect(page.getByRole("list", { name: "All apps" })).toBeVisible()
})

for (const address of ["/marketplace", "/marketplace?app=wordpress"]) {
  test(`${address} fits a phone`, async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 })
    await page.goto(address)
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375)
  })
}
