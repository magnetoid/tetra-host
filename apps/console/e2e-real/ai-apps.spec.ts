import { expect, signIn, test } from "./start"

const MCP = new URL("/mcp", process.env.TETRA_TEST_API!).href

test("a person connects an AI app, it makes a change, and they disconnect it", async ({ page, request, team }) => {
  await page.goto("/account/ai-apps")
  await signIn(page, team.owner)
  await expect(page.getByText("No AI apps yet.")).toBeVisible()
  await page.getByLabel("Name", { exact: true }).fill("Claude Code")
  await page.getByRole("radio", { name: /^Look and make changes/ }).check()
  await page.getByRole("button", { name: "Make a key" }).click()
  const shown = page.getByRole("alertdialog", { name: "The key for Claude Code" })
  const key = await shown.getByText(/^tetra_/).innerText()
  await shown.getByRole("button", { name: "Done" }).click()
  await expect(page.getByRole("list", { name: "Your AI apps" })).toContainText("May change")

  const ask = (method: string, params: object = {}) =>
    request.post(MCP, { headers: { Authorization: `Bearer ${key}` }, data: { jsonrpc: "2.0", id: 1, method, params } })
  const hello = await (await ask("initialize", { protocolVersion: "2025-06-18" })).json()
  expect(hello.result.protocolVersion).toBe("2025-06-18")
  const make = { name: "create_database", arguments: { name: "shop-db", engine: "postgres" } }
  expect((await (await ask("tools/call", make)).json()).result.isError).toBe(true)
  const made = await (await ask("tools/call", { ...make, arguments: { ...make.arguments, confirm: true } })).json()
  expect(made.result, JSON.stringify(made)).toMatchObject({ isError: false })

  await page.goto("/activity")
  await expect(page.getByText("Olive Owner through Claude Code made the database shop-db")).toBeVisible()
  await page.goto("/settings/members")
  await expect(page.getByText("1 AI app", { exact: false })).toBeVisible()

  await page.goto("/account/ai-apps")
  await page.getByRole("button", { name: "Disconnect Claude Code" }).click()
  await page.getByRole("alertdialog").getByRole("button", { name: "Disconnect" }).click()
  await expect(page.getByText("No AI apps yet.")).toBeVisible()
  expect((await ask("ping")).status()).toBe(401)
})
