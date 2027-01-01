import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { useState } from "react"
import { expect, it } from "vitest"

import { Dialog } from "./dialog"

function Page({ text }: { text?: string }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button onClick={() => setOpen(true)}>Open</button>
      <Dialog open={open} title="A window" text={text} onClose={() => setOpen(false)} footer={<button>Save</button>}>Inside</Dialog>
    </>
  )
}

it("closes with Escape and gives the keyboard back to what opened it", async () => {
  render(<Page text="What it is for." />)
  await userEvent.click(screen.getByRole("button", { name: "Open" }))
  expect(screen.getByRole("dialog", { name: "A window" })).toHaveAccessibleDescription("What it is for.")
  expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument()
  await userEvent.keyboard("{Escape}")
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Open" })).toHaveFocus()
})

it("has no empty description without a text", async () => {
  render(<Page />)
  await userEvent.click(screen.getByRole("button", { name: "Open" }))
  expect(screen.getByRole("dialog")).not.toHaveAttribute("aria-describedby")
})
