import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, it, vi } from "vitest"

import { router } from "@/test/navigation"

import { ProjectList } from "./project-list"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)

const trial = { id: "r1", project: "Imported shop", state: "staged", services: ["web", "db"], volumes: ["db-data"], actions: ["cutover", "finalize"], controls: { web: ["restart"], db: ["stop"] }, service_states: { web: "running" }, log: "<script>trial started</script>" }
const answer = (body: unknown, status = 200) => Response.json(body, { status })
const detailPath = "/api/proxy/console/imports/r1"
const restartPath = `${detailPath}/services/web/restart`
const open = async () => {
  const user = userEvent.setup()
  render(<ProjectList projects={[]} imports={[trial]} newItems={[]} now="2026-12-28T00:00:00Z" />)
  await user.click(screen.getByRole("button", { name: /^Imported shop/ }))
  return user
}

afterEach(() => {
  vi.unstubAllGlobals()
  router.refresh.mockClear()
})

it("renders real details and sends only a confirmed trial service restart", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(answer(trial)).mockResolvedValueOnce(answer(trial))
    .mockResolvedValueOnce(answer({})).mockResolvedValueOnce(answer({ ...trial, controls: {}, service_states: { web: "restarted" } }))
  vi.stubGlobal("fetch", fetch)
  const user = await open()
  expect(await screen.findByText("running")).toBeInTheDocument()
  expect(screen.getByText("Status unavailable")).toBeInTheDocument()
  expect(screen.getByText("db-data")).toBeInTheDocument()
  expect(screen.getByText(trial.log)).toBeInTheDocument()
  expect(document.querySelector("script")).toBeNull()
  expect(screen.queryByRole("button", { name: /cutover|finalize|restart db/i })).not.toBeInTheDocument()
  await user.click(screen.getByRole("button", { name: "Restart web" }))
  expect(fetch).toHaveBeenCalledTimes(1)
  await user.click(screen.getByRole("button", { name: "Cancel" }))
  expect(fetch).toHaveBeenCalledTimes(1)
  await user.click(screen.getByRole("button", { name: "Restart web" }))
  await user.click(screen.getByRole("button", { name: "Confirm restart" }))
  await waitFor(() => expect(fetch.mock.calls.map(([path, init]) => [path, init.method])).toEqual([
    [detailPath, "GET"], [detailPath, "GET"], [restartPath, "POST"], [detailPath, "GET"],
  ]))
  expect(fetch.mock.calls[1][1]).toMatchObject({ cache: "no-store" })
  expect(router.refresh).toHaveBeenCalledTimes(1)
  expect(await screen.findByText("restarted")).toBeInTheDocument()
})

it.each([{ state: "live" }, { state: "planned" }, { controls: undefined }, { controls: { db: ["restart"] }, services: ["web"] }])("does not offer restart with %j", async (change) => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(answer({ ...trial, ...change })))
  await open()
  await screen.findByText("db-data")
  expect(screen.queryByRole("button", { name: "Restart web" })).not.toBeInTheDocument()
})

it.each([{ state: "live" }, { controls: {} }, { services: ["db"] }, { id: "wrong" }])("does not send a restart if permission changed to %j", async (change) => {
  const fetch = vi.fn().mockResolvedValueOnce(answer(trial)).mockResolvedValueOnce(answer({ ...trial, ...change }))
  vi.stubGlobal("fetch", fetch)
  const user = await open()
  await user.click(await screen.findByRole("button", { name: "Restart web" }))
  await user.click(screen.getByRole("button", { name: "Confirm restart" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("no longer available")
  expect(fetch.mock.calls.map(([, init]) => init.method)).toEqual(["GET", "GET"])
})

it("reports refusal and rereads detail rather than guessing the state", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(answer(trial)).mockResolvedValueOnce(answer(trial))
    .mockResolvedValueOnce(answer({ detail: "The trial changed." }, 409)).mockResolvedValueOnce(answer({ ...trial, controls: {}, service_states: { web: "restarted" } }))
  vi.stubGlobal("fetch", fetch)
  const user = await open()
  await user.click(await screen.findByRole("button", { name: "Restart web" }))
  await user.click(screen.getByRole("button", { name: "Confirm restart" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("The trial changed.")
  expect(await screen.findByText("restarted")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Restart web" })).not.toBeInTheDocument()
})
