import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { expect, it, vi } from "vitest"

import { Checkbox, Radio, RadioGroup } from "./choice"

it("is sent with a form, as the browser's own", () => {
  const { container } = render(<form><Checkbox name="read" value="1" label="Read only" defaultChecked /></form>)
  expect(new FormData(container.querySelector("form")!).get("read")).toBe("1")
})

it("is ticked by its words too, and says what it means", async () => {
  render(<Checkbox label="Read only" about="It can't change anything." />)
  await userEvent.click(screen.getByText("Read only"))
  expect(screen.getByRole("checkbox", { name: "Read only" })).toBeChecked()
  expect(screen.getByRole("checkbox")).toHaveAccessibleDescription("It can't change anything.")
})

it("says what a choice means, and takes it", async () => {
  const onChange = vi.fn()
  render(
    <RadioGroup legend="It may" value="look" onChange={onChange}>
      <Radio value="look" label="Look" /><Radio value="change" label="Change" about="Asks you first." />
    </RadioGroup>,
  )
  expect(screen.getByRole("group", { name: "It may" })).toBeInTheDocument()
  expect(screen.getByRole("radio", { name: "Look" })).toBeChecked()
  expect(screen.getByRole("radio", { name: "Change" })).toHaveAccessibleDescription("Asks you first.")
  await userEvent.click(screen.getByRole("radio", { name: "Change" }))
  expect(onChange).toHaveBeenCalledWith("change")
})
