import AxeBuilder from "@axe-core/playwright"
import { expect, type Page } from "@playwright/test"

/**
 * It fits, and people who can't see it can use it. With a menu open only the menu is looked at: it hides the rest
 * of the page from them while it holds the keyboard, which the check can tell only of a dialog.
 */
export async function expectGood(page: Page, { menu = false } = {}) {
  const [content, window_] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth])
  expect(content).toBe(window_)
  const all = new AxeBuilder({ page })
  const { violations } = await (menu ? all.include("[role=menu]") : all).analyze()
  const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical")
  expect(serious.map((v) => [v.id, v.nodes.map((n) => n.target.join(" "))])).toEqual([])
}
