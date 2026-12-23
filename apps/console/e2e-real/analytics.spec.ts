import { createServer } from "node:http"
import type { AddressInfo } from "node:net"

import { repository } from "./repository"
import { expect, signIn, test } from "./start"

test("a site with the line on its pages: its visitors are counted, per app and per project", async ({ page, playwright, team }) => {
  const slug = `counted-${Date.now()}`
  const code = repository(slug)
  code.commit("First version")
  await page.goto("/projects")
  await signIn(page, team.owner)
  await page.getByRole("link", { name: "Add your first project" }).click()
  await page.getByLabel("Git repository").fill(code.address)
  await page.getByRole("button", { name: "Deploy" }).click()
  await expect(page.getByRole("region", { name: "Chosen deployment" }).getByRole("status")).toContainText("Live since")

  const menu = page.getByRole("navigation", { name: "Main" })
  await menu.getByRole("link", { name: "Analytics" }).click()
  await expect(page.getByRole("list", { name: `Apps of ${slug}` })).toContainText("Not counted yet.")
  await page.getByRole("list", { name: `Apps of ${slug}` }).getByRole("link", { name: slug }).click()
  await expect(page.getByText("No page views in the last 7 days.")).toBeVisible()
  const line = await page.getByText(/^<script defer/).innerText()

  // The site itself, on this machine, in a browser that finds it by its real name.
  const server = createServer((_, answer) => {
    answer.setHeader("Content-Type", "text/html")
    answer.end(`<!doctype html><head>${line}</head><h1>Shop</h1>`)
  })
  await new Promise<void>((ready) => server.listen(0, "127.0.0.1", ready))
  const browser = await playwright.chromium.launch({
    channel: "chrome",
    args: [`--host-resolver-rules=MAP *.apps.example 127.0.0.1:${(server.address() as AddressInfo).port}`],
  })
  const visitor = await browser.newContext({
    // The usual one says "Headless", as robots do.
    userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36",
  })
  // The script doesn't count browsers that say a program drives them.
  await visitor.addInitScript(() => Object.defineProperty(navigator, "webdriver", { get: () => false }))
  const site = `http://${slug}.apps.example`
  const shop = await visitor.newPage()
  const told = () => shop.waitForResponse((r) => r.url().endsWith("/api/count") && r.status() === 204)
  let counted = told()
  await shop.goto(`${site}/?email=ada@new.example`)
  await counted
  counted = told()
  await shop.evaluate(() => history.pushState({}, "", "/menu?table=4"))
  await counted
  // The same page again, only with another ending.
  await shop.evaluate(() => history.replaceState({}, "", "/menu?table=5"))
  expect(await visitor.cookies()).toEqual([])
  await browser.close()
  server.close()

  await expect(async () => {
    await page.reload()
    await expect(page.getByRole("list", { name: "Totals" })).toContainText("Visitors1Page views2", { timeout: 1000 })
  }).toPass()
  const pages = page.getByRole("list", { name: "Top pages" }).getByRole("listitem")
  await expect(pages).toHaveText(["/1", "/menu1"])
  await menu.getByRole("link", { name: "Analytics" }).click()
  await expect(page.getByRole("region", { name: slug }).getByText("1 visitor", { exact: true })).toBeVisible()
  await expect(page.getByRole("list", { name: `Apps of ${slug}` })).toContainText("2 page views")
})
