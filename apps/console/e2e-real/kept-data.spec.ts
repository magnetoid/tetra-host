import { expect, PASSWORD, signIn, test } from "./start"

test("the data of a removed app stays until it is deleted, and so does its name", async ({ page, request, team }) => {
  const api = process.env.TETRA_TEST_API!
  const signedIn = await request.post(`${api}/auth/login`, { data: { email: team.owner, password: PASSWORD } })
  const headers = { Authorization: `Bearer ${((await signedIn.json()) as { token: string }).token}` }
  const name = `alerts-${Date.now()}`
  const install = () => request.post(`${api}/apps/install`, { headers, data: { slug: "gotify", name }, timeout: 60_000 })
  expect((await install()).status()).toBe(200)

  await page.goto(`/projects/${name}/overview`)
  await signIn(page, team.owner)
  await page.getByRole("button", { name: `Actions for ${name}` }).click()
  await page.getByRole("menuitem", { name: "Remove" }).click()
  const dialog = page.getByRole("alertdialog")
  await expect(dialog.getByText("Its data stays on the server and is listed on Overview.")).toBeVisible()
  await dialog.getByLabel(`Type ${name} to confirm`).fill(name)
  await dialog.getByRole("button", { name: "Remove" }).click()

  const kept = page.getByRole("region", { name: "Removed, its data is kept" })
  await expect(kept.getByRole("listitem")).toContainText(name)
  const again = await install()
  expect(again.status()).toBe(409)
  expect(((await again.json()) as { detail: string }).detail).toContain("The data of a removed app is kept under")

  await kept.getByRole("button", { name: `Delete the data of ${name}` }).click()
  await dialog.getByLabel(`Type ${name} to confirm`).fill(name)
  await dialog.getByRole("button", { name: "Delete the data" }).click()
  await expect(page.getByText(`The data of ${name} is deleted.`)).toBeVisible()
  await expect(dialog).toBeHidden()
  await expect(kept).toBeHidden()
  expect((await install()).status()).toBe(200)
})
