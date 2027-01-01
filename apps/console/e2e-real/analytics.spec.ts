import { execFileSync } from "node:child_process"
import { appendFileSync } from "node:fs"
import path from "node:path"

import { repository } from "./repository"
import { expect, signIn, test } from "./start"

const FOLDER = process.env.TETRA_TEST_FOLDER!
const ROOT = path.join(__dirname, "../../..")
const FIREFOX = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:140.0) Gecko/20100101 Firefox/140.0"

/** What the router writes about a request that it answered, with the time that Docker puts in front. */
function served(site: string, uri: string, { kind = "text/html", status = 200, agent = FIREFOX } = {}) {
  const now = new Date()
  const about = {
    level: "info", ts: now.getTime() / 1000, logger: "http.log.access.log0", msg: "handled request",
    request: { remote_ip: "172.18.0.1", method: "GET", host: site, uri, headers: { "User-Agent": [agent], "X-Forwarded-For": ["203.0.113.7"] } },
    status, size: 2048, duration: 0.04, resp_headers: { "Content-Type": [kind] },
  }
  appendFileSync(path.join(FOLDER, "docker-state/router.log"), `${now.toISOString().replace("Z", "000000Z")} ${JSON.stringify(about)}\n`)
}

/** What the scheduler does each minute, in a panel with its plugins. It is off in these tests. */
function count() {
  execFileSync(
    process.env.TETRA_PYTHON || path.join(ROOT, ".venv/bin/python"),
    ["-c", "import asyncio, app.main; from app.modules.analytics.counting import count_new; app.main.create_app(); asyncio.run(count_new())"],
    {
      cwd: ROOT,
      env: {
        ...process.env, APP_ENV: "staging", APP_SECRET: "only-for-this-test-and-long-enough", EDGE_NETWORK: "tetra-edge",
        DATABASE_URL: `sqlite+aiosqlite:///${FOLDER}/test.db`, APPS_BASE_DOMAIN: "apps.example", DOCKER_BIN: path.join(FOLDER, "docker"),
      },
    },
  )
}

test("what the server answered is counted, with nothing added to the site", async ({ page, team }) => {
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
  const apps = page.getByRole("list", { name: `Apps of ${slug}` })
  await menu.getByRole("link", { name: "Analytics" }).click()
  await expect(apps).toContainText("Not counted yet.")
  await apps.getByRole("link", { name: slug }).click()
  await expect(page.getByText(/^Nothing counted yet\./)).toBeVisible()

  const site = `${slug}.apps.example`
  served(site, "/?email=ada@new.example")
  served(site, "/logo.png", { kind: "image/png" })
  served(site, "/menu")
  served(site, "/menu", { agent: "Googlebot/2.1" })
  served(site, "/broken", { status: 502 })
  served("somebody-else.example", "/")
  count()
  count()

  await page.reload()
  const totals = page.getByRole("list", { name: "Totals" }).getByRole("listitem")
  await expect(totals).toHaveText(["Visitors1", "Page views2", "Requests5", "Failed1", "Typical answerUnder 0.1 s"])
  await expect(page.getByRole("list", { name: "More numbers" })).toContainText("20%")
  await expect(page.getByRole("list", { name: "Pages" }).getByRole("listitem")).toHaveCount(2)
  await page.getByRole("link", { name: "Robots", exact: true }).click()
  await expect(page.getByRole("list", { name: "Robots" })).toContainText("Googlebot")
  await page.getByRole("link", { name: "Failed addresses" }).click()
  await expect(page.getByRole("list", { name: "Failed addresses" })).toContainText("502 /broken")
  await menu.getByRole("link", { name: "Analytics" }).click()
  await expect(page.getByRole("region", { name: slug }).getByText("1 visitor", { exact: true })).toBeVisible()
  await expect(apps).toContainText("2 page views")
})
