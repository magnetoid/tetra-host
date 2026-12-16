import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { useState } from "react"
import { beforeEach, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import type { Address } from "@/contract/domains"
import { ApiError } from "@/lib/errors"
import { address, waiting } from "@/test/domains"

import { AddressList } from "./address-list"

const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
beforeEach(() => {
  api.mockReset()
})

function List({ given, canChange = true }: { given: Address[]; canChange?: boolean }) {
  const [addresses, setAddresses] = useState(given)
  return <><AddressList label="Domains" addresses={addresses} canChange={canChange} onChange={setAddresses} /><Toaster /></>
}
const row = (name: string) => screen.getAllByRole("listitem").find((li) => li.textContent!.includes(name))!

it("links an address only once it is live", () => {
  render(<List given={[
    address(),
    address({ id: "a2", hostname: "shop.acme.example", state: "connecting", certificate: "waiting", reason: "The certificate is being made." }),
  ]} />)
  expect(within(row("www.acme.example")).getByRole("link")).toHaveAttribute("href", "https://www.acme.example")
  expect(row("www.acme.example")).toHaveTextContent("Live")
  expect(within(row("shop.")).queryByRole("link")).not.toBeInTheDocument()
  expect(row("shop.")).toHaveTextContent("ConnectingCheck againDeleteThe certificate is being made.")
  // It leads here already.
  expect(screen.queryByRole("group")).not.toBeInTheDocument()
})

it("shows the records that are missing", () => {
  render(<List given={[
    waiting(),
    address({ id: "a2", hostname: "acme.example", state: "connecting", points_here: false, reason: "This address doesn't lead here yet." }),
  ]} />)
  const proof = screen.getByRole("group", { name: "TXT record for www.acme.example" })
  expect(proof).toHaveTextContent("_tetra-challenge.www.acme.example")
  expect(proof).toHaveTextContent("token")
  expect(within(row("www.")).getByRole("group", { name: "CNAME record for www.acme.example" })).toHaveTextContent("edge.tetra.example")
  expect(row("www.")).not.toHaveTextContent("ALIAS")
  // Proven already, so only the way here is missing. Many providers refuse a CNAME at the top of a domain.
  expect(screen.queryByRole("group", { name: "TXT record for acme.example" })).not.toBeInTheDocument()
  expect(screen.getByRole("group", { name: "CNAME record for acme.example" })).toBeInTheDocument()
  expect(screen.getByText(/use its ALIAS or ANAME record/)).toBeInTheDocument()
})

it("copies a value", async () => {
  const user = userEvent.setup()
  render(<List given={[waiting()]} />)
  await user.click(screen.getByRole("button", { name: "Copy value of the TXT record for www.acme.example" }))
  expect(await navigator.clipboard.readText()).toBe("token")
})

it("checks again, and shows what is different now", async () => {
  render(<List given={[waiting()]} />)
  api.mockRejectedValueOnce(new ApiError(409, { detail: "TXT record not found yet." }))
  await userEvent.click(screen.getByRole("button", { name: "Check again: www.acme.example" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("TXT record not found yet.")
  expect(row("www.")).toHaveTextContent("Waiting for proof")
  api.mockResolvedValueOnce(address())
  await userEvent.click(screen.getByRole("button", { name: "Check again: www.acme.example" }))
  expect(await screen.findByText("www.acme.example is live.")).toBeInTheDocument()
  expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /again/ })).not.toBeInTheDocument()
  expect(api.mock.calls).toEqual(Array(2).fill(["/domains/a1/verify", { method: "POST" }]))
})

it("deletes only after its name was typed", async () => {
  render(<List given={[address(), address({ id: "a2", hostname: "acme.example" })]} />)
  await userEvent.click(screen.getByRole("button", { name: "Delete acme.example" }))
  const dialog = within(screen.getByRole("alertdialog", { name: "Delete acme.example?" }))
  await userEvent.type(dialog.getByRole("textbox"), "www.acme.example{Enter}")
  expect(dialog.getByRole("button", { name: "Delete" })).toBeDisabled()
  expect(api).not.toHaveBeenCalled()
  api.mockResolvedValue({ ok: true, message: "acme.example is deleted. The app still opens there until its next deployment." })
  await userEvent.clear(dialog.getByRole("textbox"))
  await userEvent.type(dialog.getByRole("textbox"), "acme.example{Enter}")
  await waitFor(() => expect(within(screen.getByRole("list", { name: "Domains" })).getAllByRole("listitem")).toHaveLength(1))
  expect(api.mock.calls).toEqual([["/domains/a2", { method: "DELETE" }]])
  expect(screen.getByText("acme.example is deleted. The app still opens there until its next deployment.")).toBeInTheDocument()
})

it("keeps an address that couldn't be deleted", async () => {
  render(<List given={[address()]} />)
  api.mockRejectedValue(new ApiError(503, { detail: "Docker doesn't answer." }))
  await userEvent.click(screen.getByRole("button", { name: "Delete www.acme.example" }))
  await userEvent.type(screen.getByRole("textbox"), "www.acme.example{Enter}")
  expect(await screen.findByText("Docker doesn't answer.")).toBeInTheDocument()
  expect(row("www.acme.example")).toBeInTheDocument()
})

it("has no buttons for members, but shows them the records", () => {
  render(<List canChange={false} given={[waiting()]} />)
  expect(screen.queryByRole("button", { name: /again|Delete/ })).not.toBeInTheDocument()
  expect(screen.getByRole("group", { name: "TXT record for www.acme.example" })).toBeInTheDocument()
})
