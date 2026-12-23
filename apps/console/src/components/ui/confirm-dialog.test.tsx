import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { useState } from "react"
import { expect, it } from "vitest"

import { ConfirmDialog } from "./confirm-dialog"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "./dropdown-menu"

function Page({ inMenu = false }: { inMenu?: boolean }) {
  const [asking, setAsking] = useState(false)
  const [gone, setGone] = useState(false)
  return (
    <main id="content" tabIndex={-1}>
      {inMenu ? (
        <DropdownMenu>
          <DropdownMenuTrigger>Actions</DropdownMenuTrigger>
          <DropdownMenuContent><DropdownMenuItem onSelect={() => setAsking(true)}>Remove</DropdownMenuItem></DropdownMenuContent>
        </DropdownMenu>
      ) : (
        !gone && <button onClick={() => setAsking(true)}>Remove</button>
      )}
      <ConfirmDialog open={asking} title="Remove it?" confirm="Yes" onClose={() => setAsking(false)}
        onConfirm={() => { setAsking(false); setGone(true) }} />
    </main>
  )
}

it("goes back to the button that asked", async () => {
  render(<Page />)
  await userEvent.click(screen.getByRole("button", { name: "Remove" }))
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }))
  await waitFor(() => expect(screen.getByRole("button", { name: "Remove" })).toHaveFocus())
})

it("goes to the page when that button is gone", async () => {
  render(<Page />)
  await userEvent.click(screen.getByRole("button", { name: "Remove" }))
  await userEvent.click(screen.getByRole("button", { name: "Yes" }))
  await waitFor(() => expect(screen.getByRole("main")).toHaveFocus())
})

it("goes back to the menu it was opened from", async () => {
  render(<Page inMenu />)
  await userEvent.click(screen.getByRole("button", { name: "Actions" }))
  await userEvent.click(screen.getByRole("menuitem", { name: "Remove" }))
  await userEvent.click(await screen.findByRole("button", { name: "Cancel" }))
  await waitFor(() => expect(screen.getByRole("button", { name: "Actions" })).toHaveFocus())
})
