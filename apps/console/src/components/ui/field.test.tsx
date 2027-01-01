import { render, screen } from "@testing-library/react"
import { expect, it } from "vitest"

import { Field, FieldSet } from "./field"
import { Input } from "./input"
import { InputGroup } from "./input-group"
import { Select } from "./select"
import { Textarea } from "./textarea"

it("joins a control with its label, help and problem", () => {
  render(<Field label="Email" help="Only for notices." problem="Not an address."><Input /></Field>)
  const input = screen.getByLabelText("Email")
  expect(input).toHaveAccessibleDescription("Only for notices. Not an address.")
  expect(input).toBeInvalid()
  expect(screen.getByRole("alert")).toHaveTextContent("Not an address.")
})

it("is valid and has no description without them", () => {
  render(<Field label="Email"><Input /></Field>)
  expect(screen.getByLabelText("Email")).toBeValid()
  expect(screen.getByLabelText("Email")).not.toHaveAttribute("aria-describedby")
})

it("says that it is optional, and not in the name", () => {
  render(<Field label="Name" optional><Input /></Field>)
  expect(screen.getByLabelText("Name")).toHaveAccessibleName("Name")
  expect(screen.getByText("(optional)")).toBeInTheDocument()
})

it.each([
  ["select", <Select key="s"><option>a</option></Select>],
  ["textarea", <Textarea key="t" />],
])("works for a %s", (_, control) => {
  render(<Field label="What">{control}</Field>)
  expect(screen.getByLabelText("What")).toBeInTheDocument()
})

it("keeps the id and the description that were given", () => {
  render(<><Field label="Email" id="email" help="One."><Input name="email" aria-describedby="more" /></Field><p id="more">Two.</p></>)
  expect(screen.getByLabelText("Email")).toHaveAttribute("id", "email")
  expect(screen.getByLabelText("Email")).toHaveAccessibleDescription("Two. One.")
})

it("can hide its label, which is still read", () => {
  render(<Field label="Find a project" hideLabel><Input type="search" /></Field>)
  expect(screen.getByRole("searchbox", { name: "Find a project" })).toBeInTheDocument()
  expect(screen.getByText("Find a project").parentElement).toHaveClass("sr-only")
})

it("says what stands beside the control", () => {
  render(<Field label="Address" help="Letters."><InputGroup end="@shop.example"><Input /></InputGroup></Field>)
  expect(screen.getByLabelText("Address")).toHaveAccessibleDescription("Letters. @shop.example")
})

it("names some controls together", () => {
  render(<FieldSet legend="When" help="At least one."><Input aria-label="a" /></FieldSet>)
  expect(screen.getByRole("group", { name: "When" })).toHaveAccessibleDescription("At least one.")
})

it("leaves a control alone that has a name of its own", () => {
  render(<Field label="Address" help="With https."><Select aria-label="Method"><option>GET</option></Select><Input /></Field>)
  expect(screen.getByLabelText("Address")).toBe(screen.getByRole("textbox"))
  expect(screen.getByLabelText("Method")).not.toHaveAttribute("id")
  expect(screen.getByLabelText("Method")).not.toHaveAttribute("aria-describedby")
})
