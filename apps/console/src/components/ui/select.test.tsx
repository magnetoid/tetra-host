import { act, cleanup, render } from "@testing-library/react"
import { useState } from "react"
import { hydrateRoot, type Root } from "react-dom/client"
import { renderToString } from "react-dom/server"
import { afterEach, expect, it, vi } from "vitest"

import { Select } from "./select"

function Form({ start = "web", changed }: { start?: string; changed?: () => void }) {
  const [value, setValue] = useState(start)
  return (
    <>
      <Select value={value} onChange={(event) => { setValue(event.target.value); changed?.() }}>
        <option value="web">web</option>
        <option value="orders">orders</option>
      </Select>
      <output>{value}</output>
    </>
  )
}

let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  cleanup()
  document.body.innerHTML = ""
})

async function wakeUp(choice?: string, changed?: () => void) {
  const page = document.createElement("div")
  document.body.append(page)
  page.innerHTML = renderToString(<Form />)
  const list = page.querySelector("select")!
  if (choice) list.value = choice
  await act(async () => { root = hydrateRoot(page, <Form changed={changed} />) })
  return [list.value, page.querySelector("output")!.textContent]
}

it("keeps a choice made before the page was ready", async () => {
  expect(await wakeUp("orders")).toEqual(["orders", "orders"])
})

it("changes nothing by itself", async () => {
  const changed = vi.fn()
  expect(await wakeUp(undefined, changed)).toEqual(["web", "web"])
  render(<Form start="gone" changed={changed} />)
  expect(changed).not.toHaveBeenCalled()
})
