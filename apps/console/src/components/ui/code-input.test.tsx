import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { useState } from "react"
import { expect, it, vi } from "vitest"

import { CodeInput } from "./code-input"
import { Field } from "./field"

function Form({ onFull }: { onFull?: () => void }) {
  const [code, setCode] = useState("")
  return (
    <form aria-label="form">
      <Field label="Code" help="From your app."><CodeInput name="code" value={code} onChange={setCode} onFull={onFull} /></Field>
    </form>
  )
}
const typed = () => new FormData(screen.getByRole<HTMLFormElement>("form")).get("code")

it("takes the digits of a code that is pasted with a space in it", async () => {
  const onFull = vi.fn()
  render(<Form onFull={onFull} />)
  await userEvent.click(screen.getByLabelText("Code"))
  await userEvent.paste("123 456")
  expect(typed()).toBe("123456")
  expect(onFull).toHaveBeenCalledTimes(1)
})

it("takes digits only, six of them, and has its help", async () => {
  render(<Form />)
  await userEvent.type(screen.getByLabelText("Code"), "1a2b3")
  expect(typed()).toBe("123")
  expect(screen.getByLabelText("Code")).toHaveAccessibleDescription("From your app.")
  expect(screen.getByLabelText("Code")).toHaveAttribute("autocomplete", "one-time-code")
})
