import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { expect, it, vi } from "vitest"

import { failed, now, ready } from "@/test/deployments"

import { VersionBand } from "./version-band"

const versions = [ready("a", 16), ready("b", 7), ready("b2", 6.95), ready("c", 6.9), ready("d", 2), failed("x", 1)]

it("is hidden from screen readers when small", () => {
  render(<VersionBand deployments={versions} now={now} size="small" />)
  expect(screen.queryByRole("button")).not.toBeInTheDocument()
})

it("names every block and failure when large", () => {
  render(<VersionBand deployments={versions} now={now} size="large" onSelect={() => {}} />)
  expect(screen.getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
    "Change a, live from 29 Nov to 8 Dec",
    "2 versions, 8 Dec",
    "Change c, live from 8 Dec to 13 Dec",
    "Change d, live since 13 Dec",
    "Change x, failed on 14 Dec",
  ])
})

it("says which deployments were chosen", async () => {
  const onSelect = vi.fn()
  render(<VersionBand deployments={versions} now={now} size="large" selected="d" onSelect={onSelect} />)
  expect(screen.getByRole("button", { pressed: true })).toHaveAccessibleName(/Change d/)
  await userEvent.click(screen.getByRole("button", { name: /2 versions/ }))
  expect(onSelect).toHaveBeenCalledWith(["b", "b2"])
})

it("names failures that are close together", () => {
  render(<VersionBand deployments={[ready("a", 16), failed("x", 4.1), failed("y", 4)]} now={now} size="large" />)
  expect(screen.getByRole("button", { name: "2 deployments, failed on 11 Dec" })).toBeInTheDocument()
})
