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
  const shown = page.getByRole("dialog", { name: "WordPress" })
  await expect(shown.getByRole("button", { name: "Install" })).toBeVisible()

  // Back closes the window over the same list, and so does Escape, with the keyboard where it was.
  await page.goBack()
  await expect(shown).toBeHidden()
  await page.getByRole("link", { name: "WordPress", exact: true }).press("Enter")
  await expect(shown.getByRole("button", { name: "Install" })).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(shown).toBeHidden()
  await expect(page).toHaveURL("/marketplace?project=harbor-cafe&search=press+word")
  await expect(page.getByRole("link", { name: "WordPress", exact: true })).toBeFocused()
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

test("an app gets a project of its own, made in its window", async ({ page }) => {
  await page.goto("/marketplace")
  await page.getByRole("list", { name: "Popular" }).getByRole("link", { name: "Ghost" }).click()
  const shown = page.getByRole("dialog", { name: "Ghost" })
  await shown.getByLabel("Project").selectOption("New project")
  await shown.getByLabel("Name of the new project").fill("My Blog")
  await expectGood(page)
  await page.screenshot({ path: "test-results/marketplace-window.png" })
  await shown.getByRole("button", { name: "Install" }).click()
  await expect(page).toHaveURL("/projects/my-blog/overview")
  await expect(page.getByRole("link", { name: "ghost", exact: true })).toBeVisible()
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

for (const address of ["/marketplace", "/marketplace?app=wordpress", "/marketplace?list=top"]) {
  test(`${address} fits a phone`, async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 })
    await page.goto(address)
    await expect(address.includes("app=") ? page.getByRole("dialog") : page.getByRole("heading", { level: 1 })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375)
  })
}

test("what is popular leads to an app of ours, and Back returns to the same list", async ({ page }) => {
  await page.goto("/marketplace?project=harbor-cafe")
  await page.getByRole("link", { name: "Popular today" }).click()
  await expect(page).toHaveURL("/marketplace?project=harbor-cafe&list=today")
  await page.getByRole("link", { name: "Install Uptime Kuma" }).click()
  const shown = page.getByRole("dialog", { name: "Uptime Kuma" })
  await expect(shown.getByRole("button", { name: "Install" })).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(page).toHaveURL("/marketplace?project=harbor-cafe&list=today")
  await expect(page.getByRole("table", { name: "Popular today" })).toBeVisible()
})

test("a platform admin hides a project and shows it again", async ({ page }) => {
  await page.goto("/marketplace?list=top")
  await page.getByRole("button", { name: "Hide example/team-chat" }).click()
  await expect(page.getByRole("button", { name: "Hide example/team-chat" })).toBeHidden()
  await page.getByRole("button", { name: "Show again: example/team-chat" }).click()
  await expect(page.getByRole("button", { name: "Hide example/team-chat" })).toBeVisible()
})
