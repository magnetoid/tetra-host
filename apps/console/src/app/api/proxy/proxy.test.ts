import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { DELETE, GET } from "./[...path]/route"

beforeEach(() => vi.stubEnv("TETRA_SAMPLE_DATA", "1"))
afterEach(() => vi.unstubAllEnvs())

const send = (handler: typeof GET, method: string, path: string) =>
  handler(new Request(`http://test/api/proxy/${path}`, { method }), {
    params: Promise.resolve({ path: path.split("?")[0].split("/") }),
  })

it("passes the query on and the answer back", async () => {
  const answer = await send(GET, "GET", "console/projects/harbor-cafe?env=new-menu")
  expect(answer.status).toBe(200)
  expect(await answer.json()).toMatchObject({ environment: { slug: "new-menu" } })
})

it("keeps the status and the whole body of a refusal", async () => {
  const answer = await send(DELETE, "DELETE", "console/projects/harbor-cafe")
  expect(answer.status).toBe(409)
  expect(await answer.json()).toMatchObject({ left: ["web", "database"] })
})

it("answers 204 without a body", async () => {
  const answer = await send(DELETE, "DELETE", "console/projects/spring-campaign")
  expect(answer.status).toBe(204)
  expect(await answer.text()).toBe("")
})

it("answers 503 when nothing is connected", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  expect((await send(GET, "GET", "plugins")).status).toBe(503)
})
