import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import MenuPage from "@/app/(console)/[menu]/page"
import { Toaster } from "@/components/ui/toaster"
import type { LlmModels } from "@/contract/llm-models"
import { setStage, stage } from "@/test/admin"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

import { find, perMillion, tokens } from "./model-words"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

beforeEach(() => {
  vi.clearAllMocks()
  setStage(client, server)
})

const open = async () =>
  renderServer(<>{await MenuPage({ params: Promise.resolve({ menu: "llm-models" }), searchParams: Promise.resolve({}) })}<Toaster /></>)
const names = () => within(screen.getByRole("table", { name: "Models" })).getAllByRole("button").map((b) => b.textContent)

it("asks for a key first, and lists every model once there is one", async () => {
  stage.store.llm.source = null
  await open()
  expect(screen.queryByRole("table")).not.toBeInTheDocument()
  const key = screen.getByLabelText("API key")
  expect(key).toHaveAttribute("type", "password")
  await userEvent.type(key, "wrong{Enter}")
  expect(await screen.findByText("This key isn't accepted.")).toBeInTheDocument()
  await userEvent.clear(key)
  await userEvent.type(key, "sk-sample-1234{Enter}")
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  expect(stage.store.llm.source).toEqual({ ends_in: "1234", from_server: false, readable: true })
  expect(screen.queryByDisplayValue("sk-sample-1234")).not.toBeInTheDocument()
})

it("switches models on and off, and shows those that are on by themselves", async () => {
  await open()
  const small = screen.getByRole("switch", { name: "Small Sample is on" })
  expect(small).not.toBeChecked()
  await userEvent.click(small)
  await waitFor(() => expect(small).toBeChecked())
  await userEvent.click(screen.getByRole("button", { name: "Switched on (4)" }))
  expect(names()).toEqual(["Claude Large Sample", "Claude Small Sample", "Llama Sample 70B", "Small Sample"])
  expect(stage.store.llm.models.find((m) => m.id === "mistral/small-sample")?.on).toBe(true)
})

it("doesn't let one without a fixed price be switched on, and says why", async () => {
  await open()
  expect(screen.getByRole("switch", { name: "Changing Price is on" })).toBeDisabled()
  await userEvent.click(screen.getByRole("button", { name: "Changing Price" }))
  expect(within(screen.getByRole("dialog")).getByText(/a spending limit couldn't hold/)).toBeInTheDocument()
})

it("finds models by words, maker, ability and price", async () => {
  await open()
  await userEvent.type(screen.getByLabelText("Search models"), "sample llama")
  expect(names()).toEqual(["Llama Sample 70B"])
  await userEvent.clear(screen.getByLabelText("Search models"))
  await userEvent.selectOptions(screen.getByLabelText("What it can do"), "Video")
  expect(names()).toEqual(["Gemini Sample"])
  await userEvent.selectOptions(screen.getByLabelText("What it can do"), "")
  await userEvent.selectOptions(screen.getByLabelText("Price of a million tokens"), "Free")
  expect(names()).toEqual(["Free Sample"])
  await userEvent.selectOptions(screen.getByLabelText("Maker"), "Google")
  expect(screen.getByText(/No model matches/)).toBeInTheDocument()
})

it("shows others only the models, without the key, switches or where they come from", async () => {
  stage.answer = (path, body) => path !== "/console/llm-models" ? body : ({
    ...(body as LlmModels), manages: false, usable: false, source: null, models: (body as LlmModels).models.filter((m) => m.on),
  })
  const { container } = await open() as unknown as { container: HTMLElement }
  expect(names()).toHaveLength(3)
  expect(screen.queryByRole("switch")).not.toBeInTheDocument()
  expect(screen.getByText(/can't use them yet/)).toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Llama Sample 70B" }))
  expect(screen.queryByRole("button", { name: "Ask" })).not.toBeInTheDocument()
  expect(container.textContent).not.toMatch(/openrouter/i)
})

it("says prices and sizes shortly", () => {
  expect([3, 0.3, 0.0375, 1.25, 0].map(perMillion)).toEqual(["$3", "$0.30", "$0.0375", "$1.25", "$0"])
  expect([128_000, 1_048_576, 0].map(tokens)).toEqual(["128K", "1M", "Unknown"])
  expect(find([], { words: "a", maker: "", ability: "", price: "" })).toEqual([])
})

it("asks a model that is on one question", async () => {
  await open()
  expect(screen.getByText("https://panel.example/ai/v1")).toBeInTheDocument()
  await userEvent.click(screen.getByRole("button", { name: "Small Sample" }))
  expect(screen.queryByRole("button", { name: "Ask" })).not.toBeInTheDocument()
  await userEvent.keyboard("{Escape}")
  await userEvent.click(screen.getByRole("button", { name: "Llama Sample 70B" }))
  await userEvent.click(screen.getByRole("button", { name: "Ask" }))
  expect(screen.getByText("Write something first.")).toBeInTheDocument()
  await userEvent.type(screen.getByLabelText("Try it"), "Hello")
  await userEvent.click(screen.getByRole("button", { name: "Ask" }))
  expect(await screen.findByText("You asked: Hello")).toBeInTheDocument()
  expect(screen.getByText("It cost less than a cent.")).toBeInTheDocument()
})

it("lets accounts in, and the platform's own always", async () => {
  await open()
  expect(screen.getByRole("switch", { name: "Northlight Studio" })).toBeDisabled()
  const juniper = screen.getByRole("switch", { name: "Juniper Books" })
  await userEvent.click(juniper)
  await waitFor(() => expect(juniper).toBeChecked())
  expect(stage.store.llm.accounts[1]).toMatchObject({ account: "juniper", on: true })
})

it("says that the list can't be read, and keeps the key at hand", async () => {
  const answer = server.getMockImplementation()!
  server.mockImplementation(async (path: string, ...rest: unknown[]) => {
    const body = await answer(path, ...rest)
    return path === "/console/llm-models" ? { ...(body as LlmModels), models: [], problem: "The list can't be read now." } : body
  })
  await open()
  expect(screen.getByText("The list can't be read now.")).toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Replace" })).toBeInTheDocument()
})
