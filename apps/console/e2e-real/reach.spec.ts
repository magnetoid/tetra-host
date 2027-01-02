import { expect, PASSWORD, signIn, test } from "./start"

const API = process.env.TETRA_TEST_API!

test("somebody invited to one project sees that one, until the owner gives another", async ({ page, browser, team }) => {
  const signedIn = await (await page.request.post(`${API}/auth/login`, { data: { email: team.owner, password: PASSWORD } })).json()
  const headers = { Authorization: `Bearer ${signedIn.token}` }
  for (const name of ["Shop", "Blog"]) {
    const made = await page.request.post(`${API}/teams/${team.slug}/projects`, { headers, data: { name } })
    expect(made.ok(), await made.text()).toBe(true)
  }

  await page.goto("/settings/members")
  await signIn(page, team.owner)
  // The sign-in page has an Email too.
  await expect(page.getByRole("heading", { name: "Invite someone" })).toBeVisible()
  const iva = `iva@${team.slug}.example`
  await page.getByLabel("Email", { exact: true }).fill(iva)
  await page.getByRole("radio", { name: "Only what I choose" }).check()
  await page.getByText("Look at it Shop").click()
  await page.getByRole("button", { name: "Make an invitation link" }).click()
  const link = await page.getByRole("alertdialog").getByText(/accept-invite/).innerText()
  await page.getByRole("button", { name: "Done" }).click()

  const elsewhere = await browser.newContext()
  const theirs = await elsewhere.newPage()
  await theirs.goto(link)
  await theirs.getByLabel("Your name").fill("Iva New")
  await theirs.getByLabel("Password").fill(PASSWORD)
  await theirs.getByRole("button", { name: "Join the team" }).click()
  await expect(theirs).toHaveURL("/projects")
  await expect(theirs.getByRole("link", { name: "Shop", exact: true })).toBeVisible()
  await expect(theirs.getByRole("link", { name: "Blog", exact: true })).toHaveCount(0)
  await expect(theirs.getByRole("navigation", { name: "Main" }).getByRole("link")).toHaveText(["Projects"])
  await theirs.getByRole("link", { name: "Shop", exact: true }).click()
  await expect(theirs.getByRole("heading", { level: 1, name: "Shop" })).toBeVisible()
  await expect(theirs.getByText("couldn't be loaded")).toHaveCount(0)
  await theirs.goto("/projects/blog")
  await expect(theirs.getByRole("heading", { level: 1, name: "Blog" })).toHaveCount(0)

  // The owner takes Shop back and gives Blog. It counts from the next page.
  await page.reload()
  await page.getByRole("button", { name: "Change what Iva New can reach" }).click()
  const form = page.getByRole("dialog", { name: "What Iva New can reach" })
  await form.getByText("Look at it Shop").click()
  await form.getByText("Look at it Blog").click()
  await form.getByRole("button", { name: "Save" }).click()
  await expect(form).toBeHidden()
  await theirs.goto("/projects")
  await expect(theirs.getByRole("link", { name: "Blog", exact: true })).toBeVisible()
  await expect(theirs.getByRole("link", { name: "Shop", exact: true })).toHaveCount(0)
  await elsewhere.close()
})
