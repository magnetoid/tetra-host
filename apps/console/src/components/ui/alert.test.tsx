import { render, screen } from "@testing-library/react"
import { expect, it } from "vitest"

import { Alert, Problem } from "./alert"

it("is nothing at all without a problem", () => {
  const { container } = render(<><Problem>{""}</Problem><Problem>{null}</Problem></>)
  expect(container).toBeEmptyDOMElement()
})

it("says a problem at once", () => {
  render(<Problem>Type an address.</Problem>)
  expect(screen.getByRole("alert")).toHaveTextContent("Type an address.")
})

it("has a title, words and something to do, and its icon is silent", () => {
  const { container } = render(<Alert tone="warn" live="status" title="DNS isn't ready" action={<button>Check</button>}>It can take an hour.</Alert>)
  expect(screen.getByRole("status")).toHaveTextContent("DNS isn't ready")
  expect(screen.getByRole("button", { name: "Check" })).toBeInTheDocument()
  expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true")
})
