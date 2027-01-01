import "@testing-library/jest-dom/vitest"
import { cleanup } from "@testing-library/react"
import { afterEach, vi } from "vitest"

// A page asks this before it is read again. In tests the panel always answers.
vi.mock("@/lib/may-read-again", () => ({ mayReadAgain: vi.fn(async () => true) }))

// jsdom lacks these browser APIs that Radix/cmdk (and other UI primitives) rely on.
class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverMock as unknown as typeof ResizeObserver
Element.prototype.scrollIntoView ??= () => {}
document.elementFromPoint ??= () => null
globalThis.matchMedia ??= ((query: string) => ({
  matches: false,
  media: query,
  onchange: null,
  addListener: () => {},
  removeListener: () => {},
  addEventListener: () => {},
  removeEventListener: () => {},
  dispatchEvent: () => false,
})) as unknown as typeof matchMedia

// Menus and dialogs use pointer capture, which jsdom lacks too.
Element.prototype.hasPointerCapture ??= () => false
Element.prototype.setPointerCapture ??= () => {}
Element.prototype.releasePointerCapture ??= () => {}

afterEach(cleanup)
