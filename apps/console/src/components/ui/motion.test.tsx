import { act, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, it, vi } from "vitest"

import { SlideMark } from "@/components/shell/slide-mark"

import { CopyButton } from "./copy-button"
import { CountUp } from "./count-up"
import { Loading, Skeleton } from "./skeleton"

afterEach(() => { delete (Element.prototype as { animate?: unknown }).animate })

it("says that something is loading, to screen readers too", () => {
  render(<Loading><Skeleton className="w-40" /></Loading>)
  expect(screen.getByRole("status")).toHaveTextContent("Loading")
  expect(screen.getByRole("status").querySelector("[aria-hidden=true].skeleton")).not.toBeNull()
})

it("shows the number at once where nothing can move", () => {
  render(<CountUp text="$1,234.50" />)
  expect(screen.getByText("$1,234.50")).toBeInTheDocument()
})

it("shows for a moment that something was copied", async () => {
  vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: vi.fn(async () => {}) } })
  render(<CopyButton text="abc" what="secret" />)
  const button = screen.getByRole("button", { name: "Copy secret" })
  expect(button).not.toHaveAttribute("data-copied")
  await userEvent.click(button)
  expect(button).toHaveAttribute("data-copied")
})

function Menu({ current, name = "test" }: { current: string; name?: string }) {
  return (
    <nav>
      {["a", "b"].map((key) => <a key={key} href={`/${key}`} aria-current={key === current ? "page" : undefined}>{key}</a>)}
      <SlideMark name={name} current={current} shape="bar" />
    </nav>
  )
}

it("slides the mark from the last current link to the new one", async () => {
  let finish = () => {}
  const animate = vi.fn(() => ({ finished: new Promise<void>((done) => { finish = done }), cancel: () => {} }))
  Element.prototype.animate = animate as unknown as Element["animate"]
  vi.stubGlobal("matchMedia", () => ({ matches: false }))
  const left = vi.spyOn(HTMLElement.prototype, "offsetLeft", "get").mockImplementation(function (this: HTMLElement) {
    return this.textContent === "b" ? 80 : 0
  })
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(40)
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(30)

  const { rerender, container } = render(<Menu current="a" />)
  const nav = container.querySelector("nav")!
  // Nowhere to come from yet.
  expect(animate).not.toHaveBeenCalled()

  rerender(<Menu current="b" />)
  expect(animate).toHaveBeenCalledTimes(1)
  expect((animate.mock.calls[0] as unknown as [Keyframe[]])[0][0].transform).toContain("translate(-80px, 0px)")
  expect(nav).toHaveAttribute("data-sliding")
  await act(async () => { finish() })
  expect(nav).not.toHaveAttribute("data-sliding")
  left.mockRestore()
})

it("forgets where the mark was once its menu is gone, but not when the menu is only made again", async () => {
  const animate = vi.fn(() => ({ finished: new Promise<void>(() => {}), cancel: () => {} }))
  Element.prototype.animate = animate as unknown as Element["animate"]
  vi.stubGlobal("matchMedia", () => ({ matches: false }))
  vi.spyOn(HTMLElement.prototype, "offsetLeft", "get").mockImplementation(function (this: HTMLElement) {
    return this.textContent === "b" ? 80 : 0
  })
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(40)
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(30)

  // Another page of the same kind: its menu is a new one, and the mark still comes from the old place.
  const first = render(<Menu key="one" name="again" current="a" />)
  first.rerender(<Menu key="two" name="again" current="b" />)
  expect(animate).toHaveBeenCalledTimes(1)

  // Left altogether, and back later on another link: nothing to slide from.
  first.unmount()
  await act(async () => { await new Promise((done) => setTimeout(done, 5)) })
  render(<Menu name="again" current="a" />)
  expect(animate).toHaveBeenCalledTimes(1)
  vi.restoreAllMocks()
})
