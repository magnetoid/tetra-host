import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { expect, it, vi } from "vitest"

import { failed, now, ready } from "@/test/deployments"

import { VersionBand } from "./version-band"

const versions = [ready("a", 16), ready("b", 7), ready("c", 6.9), ready("d", 2), failed("x", 1)]

it("is hidden from screen readers when small", () => {
  render(<VersionBand deployments={versions} now={now} size="small" />)
  expect(screen.queryByRole("button")).not.toBeInTheDocument()
})

it("names every block and failure when large", () => {
  render(<VersionBand deployments={versions} now={now} size="large" onSelect={() => {}} />)
  expect(screen.getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
    "2 versions, 29 Nov to 8 Dec",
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
  expect(onSelect).toHaveBeenCalledWith(["a", "b"])
})
