import { expect, it } from "vitest"

import { pageAddress, panelAddress } from "./panel-address"

it.each([
  ["/projects/shop/apps/web/settings/git?env=staging&id=3", "/projects/shop/overview?env=staging&open=app%3Aweb&tab=settings%2Fgit&id=3"],
  ["/projects/shop/apps/web/overview", "/projects/shop/overview?open=app%3Aweb&tab=overview"],
  ["/projects/shop/apps/web", "/projects/shop/overview?open=app%3Aweb"],
  ["/projects/shop/databases/7", "/projects/shop/overview?open=database%3A7"],
])("shows %s beside the map", (page, panel) => expect(panelAddress(page, "shop")).toBe(panel))

it.each([
  "/projects/shop/overview", "/projects/shop/dns", "/projects/shop/settings/general", "/projects/other/apps/web/overview",
  "https://shop.example/projects/shop/apps/web/overview", "//evil.example/projects/shop/apps/web/overview", "/domains/shop.example", "#top", "",
  "mailto:a@shop.example", "/projects/shop/apps/%E0%A4%A/overview",
])("leaves %s alone", (page) => expect(panelAddress(page, "shop")).toBeNull())

it.each([
  "/projects/shop/apps/web/deployments?env=staging&id=d3", "/projects/shop/apps/web/settings/git", "/projects/shop/databases/7?env=staging",
  "/projects/shop/apps/web/logs?level=error", "/projects/shop/apps/my%20caf%C3%A4%2F2/variables", "/projects/shop/apps/web",
])("leads back to %s", (page) => {
  const panel = panelAddress(page, "shop")!
  expect(pageAddress(new URL(panel, "http://x").searchParams, "shop")).toBe(page)
})

it("has no page when nothing is open", () => {
  expect(pageAddress(new URLSearchParams("env=staging"), "shop")).toBeNull()
  expect(pageAddress(new URLSearchParams("open=nonsense"), "shop")).toBeNull()
})
