import { act, fireEvent, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import TabPage from "@/app/(console)/projects/[project]/[tab]/page"
import type { ProjectMapData } from "@/contract/map"
import type { Deployment } from "@/contract/projects"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"
import { now } from "@/test/deployments"
import { offered } from "@/test/menu"
import { router } from "@/test/navigation"
import { renderServer, settled } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const browser = vi.hoisted(() => ({ cookie: undefined as string | undefined }))
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (name: string) => (name === "tetra-overview" && browser.cookie ? { value: browser.cookie } : undefined) }),
  headers: async () => new Headers(),
}))
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
const told = vi.hoisted(() => ({ refused: "", role: "", busy: "" }))
vi.mock("@/lib/api-server", async (original) => {
  const real = await original<typeof import("@/lib/api-server")>()
  return {
    ...real,
    api: async (path: string, init?: object) => {
      if (told.refused && path.includes(told.refused)) throw new ApiError(502, { detail: "Down" })
      const body = await real.api<{ person?: object; services?: object[] }>(path, init)
      if (told.busy && body.services) return { ...body, services: body.services.map((s) => ({ ...s, busy: told.busy })) }
      return told.role && path === "/meta/capabilities" ? { ...body, person: { ...body.person, role: told.role } } : body
    },
  }
})

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now })
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  Object.assign(told, { refused: "", role: "", busy: "" })
  browser.cookie = "map"
  sessionStorage.clear()
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
})

const page = async (project: string, search: Record<string, string> = {}) =>
  TabPage({ params: Promise.resolve({ project, tab: "overview" }), searchParams: Promise.resolve(search) })
/** Waits for the map itself, which is loaded on its own. */
async function open(project: string, search: Record<string, string> = {}) {
  const shown = await renderServer(await page(project, search))
  await screen.findAllByRole("button", { name: /^Actions for / }, { timeout: 10_000 })
  return shown
}
const card = (name: RegExp) => screen.getByRole("link", { name })
const menuOf = async (name: string) => {
  await userEvent.click(screen.getByRole("button", { name: `Actions for ${name}` }))
  await screen.findAllByRole("menuitem")
  return offered()
}
const PLACES = "/console/projects/harbor-cafe/map/places?env=production"
const map = (project: string) => backend<ProjectMapData>(`/console/projects/${project}/map?env=production`)

describe("the cards", () => {
  it("say what each service is, how it is and what it uses", async () => {
    await open("harbor-cafe")
    expect(card(/^web,/)).toHaveAccessibleName("web, app, live since 13 Dec, uses database")
    expect(card(/^database,/)).toHaveAccessibleName("database, database, running, keeps data")
    expect(screen.getByText("harbor-cafe.example")).toBeInTheDocument()
    expect(screen.getByText("Live since 13 Dec")).toBeInTheDocument()
    expect(card(/^web,/)).toHaveAttribute("href", "/projects/harbor-cafe/overview?open=app%3Aweb&tab=overview")
  })

  it("say what failed and lead to that log", async () => {
    await open("field-notes")
    const [failed] = await backend<Deployment[]>("/console/projects/field-notes/deployments?env=production&app=web")
    expect(screen.getByRole("link", { name: "Build failed 15 Dec, 02:24" }))
      .toHaveAttribute("href", `/projects/field-notes/overview?open=app%3Aweb&tab=deployments&id=${failed.id}`)
    expect(card(/^web,/)).toHaveAccessibleName("web, app, build failed 15 Dec, 02:24, the version from 7 Dec still runs, keeps uploads")
  })

  it("come from plugins too, and one that can't be read stops nothing", async () => {
    await backend("/plugins/storage", { method: "PUT", body: { enabled: true } })
    told.refused = "/harbor-cafe/mail"
    vi.spyOn(console, "error").mockImplementation(() => {})
    await open("harbor-cafe")
    expect(await screen.findByRole("link", { name: "Menu photos, file storage" })).toHaveAttribute("href", "/projects/harbor-cafe/storage")
    expect(screen.queryByRole("link", { name: /, mail/ })).toBeNull()
    expect(card(/^web,/)).toBeInTheDocument()
  })

  it("are there without the rest when the map can't be read", async () => {
    told.refused = "/harbor-cafe/map"
    vi.spyOn(console, "error").mockImplementation(() => {})
    await open("harbor-cafe")
    expect(card(/^web,/)).toHaveAccessibleName("web, app, live since 13 Dec")
    expect(screen.getByText("What uses what couldn't be read just now.")).toBeInTheDocument()
  })
})

describe("when the page is read again", () => {
  const again = async (shown: Awaited<ReturnType<typeof open>>, project = "harbor-cafe", search = {}) => {
    shown.rerender(await settled(await page(project, search)))
    await act(async () => {})
  }

  it("a plugin that stays silent stops nothing", async () => {
    await backend("/plugins/storage", { method: "PUT", body: { enabled: true } })
    told.refused = "/harbor-cafe/mail"
    vi.spyOn(console, "error").mockImplementation(() => {})
    const shown = await open("harbor-cafe")
    await screen.findByRole("link", { name: "Menu photos, file storage" })
    await again(shown)
    await again(shown)
    expect(card(/^Menu photos,/)).toBeInTheDocument()
    expect(card(/^web,/)).toBeInTheDocument()
  })

  it("another environment starts anew, without the cards of the last one", async () => {
    const shown = await open("harbor-cafe")
    await screen.findByRole("link", { name: /, mail/ })
    await again(shown, "harbor-cafe", { env: "new-menu" })
    await screen.findAllByRole("button", { name: /^Actions for / }, { timeout: 10_000 })
    expect(screen.queryByRole("link", { name: /, mail/ })).toBeNull()
  })

  it("the cards stay where they are when the map can't be read this time, and move again later", async () => {
    await backend(PLACES, { method: "PUT", body: { places: [{ card: "service:web", x: 500, y: 500 }, { card: "service:db-harbor", x: 0, y: 0 }] } })
    const at = () => document.querySelector<HTMLElement>('[data-id="service:web"]')!.style.transform
    const shown = await open("harbor-cafe")
    expect(at()).toContain("500px")
    told.refused = "/harbor-cafe/map"
    vi.spyOn(console, "error").mockImplementation(() => {})
    await again(shown)
    expect(at()).toContain("500px")
  })

  it("nobody moves a card before the places are known", async () => {
    told.refused = "/harbor-cafe/map"
    vi.spyOn(console, "error").mockImplementation(() => {})
    const shown = await open("harbor-cafe")
    expect(await menuOf("web")).not.toContain("Move")
    await userEvent.keyboard("{Escape}")
    expect(screen.queryByRole("button", { name: "Tidy up" })).toBeNull()
    told.refused = ""
    await again(shown)
    expect(await menuOf("web")).toContain("Move")
  })
})

describe("while the map is open", () => {
  it.each([
    ["every half minute", "", 30],
    ["every few seconds while a database is made", "starting", 3],
    ["every few seconds while a backup is restored", "restoring", 3],
  ])("it is read again %s", async (_, busy, seconds) => {
    vi.useRealTimers() // Only the date is made up in this file.
    vi.useFakeTimers({ now })
    told.busy = busy
    await renderServer(await page("harbor-cafe"))
    await act(() => vi.advanceTimersByTimeAsync((seconds - 1) * 1000))
    expect(router.refresh).not.toHaveBeenCalled()
    await act(() => vi.advanceTimersByTimeAsync(1000))
    expect(router.refresh).toHaveBeenCalledTimes(1)
  })
})

describe("the menu of a card", () => {
  it("has what goes for an app from Git, and for a database", async () => {
    await open("harbor-cafe")
    expect(await menuOf("web")).toEqual(["Open", "Visit (opens in a new tab)", "See logs", "Deploy", "Restart", "Stop", "Move", "Remove"])
    await userEvent.keyboard("{Escape}")
    expect(await menuOf("database")).toEqual(["Open", "Restart", "Stop", "Move", "Remove"])
  })

  it("looks and deploys for a member, who can't move cards or tidy up", async () => {
    told.role = "member"
    await open("harbor-cafe")
    expect(await menuOf("web")).toEqual(["Open", "Visit (opens in a new tab)", "See logs", "Deploy"])
    await userEvent.keyboard("{Escape}")
    expect(screen.queryByRole("button", { name: "Tidy up" })).toBeNull()
    fireEvent.contextMenu(document.querySelector(".react-flow__pane")!)
    expect(screen.queryByRole("menu")).toBeNull()
  })

  it("opens with the right button too", async () => {
    await open("harbor-cafe")
    fireEvent.contextMenu(card(/^web,/), { clientX: 30, clientY: 40 })
    expect(await screen.findByRole("menu", { name: "Actions for web" })).toBeInTheDocument()
  })

  it("asks before it removes, and the question outlives the menu", async () => {
    await open("harbor-cafe")
    await menuOf("database")
    await userEvent.click(screen.getByRole("menuitem", { name: "Remove" }))
    const question = await screen.findByRole("alertdialog", { name: "Remove database?" })
    await userEvent.type(within(question).getByRole("textbox"), "database")
    await userEvent.click(within(question).getByRole("button", { name: "Remove" }))
    await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  })
})

describe("with the keyboard", () => {
  it("goes from card to card with the arrow keys", async () => {
    await open("harbor-cafe")
    act(() => card(/^web,/).focus())
    await userEvent.keyboard("{ArrowRight}")
    expect(card(/^database,/)).toHaveFocus()
    await userEvent.keyboard("{ArrowLeft}")
    expect(card(/^web,/)).toHaveFocus()
  })

  it("moves a card, keeps it there, and the others where they were shown", async () => {
    await open("harbor-cafe")
    await menuOf("web")
    await userEvent.click(screen.getByRole("menuitem", { name: "Move" }))
    await waitFor(() => expect(card(/^web,/)).toHaveFocus())
    expect(screen.getByText("Moving web. Use the arrow keys, then Enter. Escape puts it back.")).toBeInTheDocument()
    await userEvent.keyboard("{ArrowDown}{ArrowDown}{ArrowRight}{Enter}")
    await waitFor(() => expect(api).toHaveBeenCalledWith(PLACES, expect.objectContaining({ method: "PUT" })), { timeout: 3000 })
    const { places } = await map("harbor-cafe")
    expect(places).toContainEqual({ card: "service:web", x: 20, y: 40 })
    expect(places).toContainEqual({ card: "service:db-harbor", x: 380, y: 0 })
    // The arrow leaves from the middle of its new right side.
    expect(document.querySelector(".react-flow__edge path")).toHaveAttribute("d", expect.stringMatching(/^M280,88 /))
  })
})

describe("after a question from a card's menu", () => {
  it.each([
    ["Stop", "Stop web?", "{Escape}"], ["Remove", "Remove web?", "{Escape}"], ["Stop", "Stop web?", "{Tab}{Enter}"],
  ])("the keyboard is back on the card: %s, %s, %s", async (action, title, keys) => {
    await open("harbor-cafe")
    act(() => screen.getByRole("button", { name: "Actions for web" }).focus())
    await userEvent.keyboard("{Enter}")
    act(() => screen.getByRole("menuitem", { name: action }).focus())
    await userEvent.keyboard("{Enter}")
    const question = await screen.findByRole("alertdialog", { name: title })
    await waitFor(() => expect(question).toContainElement(document.activeElement as HTMLElement))
    await userEvent.keyboard(keys)
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
    expect(api.mock.calls.some(([path]) => path === "/apps/web/stop")).toBe(keys !== "{Escape}")
    await waitFor(() => expect(card(/^web,/)).toHaveFocus())
  })
})

describe("Escape while a card is moved", () => {
  it("puts it back and saves nothing", async () => {
    await open("harbor-cafe")
    await menuOf("web")
    await userEvent.click(screen.getByRole("menuitem", { name: "Move" }))
    await waitFor(() => expect(card(/^web,/)).toHaveFocus())
    const at = () => document.querySelector<HTMLElement>('[data-id="service:web"]')!.style.transform
    const before = at()
    await userEvent.keyboard("{ArrowDown}{ArrowRight}")
    expect(at()).not.toBe(before)
    await userEvent.keyboard("{Escape}")
    expect(at()).toBe(before)
    await new Promise((done) => setTimeout(done, 700))
    expect(api).not.toHaveBeenCalledWith(PLACES, expect.objectContaining({ method: "PUT" }))
  })
})

describe("the tools", () => {
  it("tidy up for everybody, and hide the arrows", async () => {
    await backend(PLACES, { method: "PUT", body: { places: [{ card: "service:web", x: 500, y: 500 }] } })
    await open("harbor-cafe")
    await userEvent.click(screen.getByRole("button", { name: "Tidy up" }))
    await waitFor(async () => expect((await map("harbor-cafe")).places).toEqual([]))
    const arrows = screen.getByRole("button", { name: "Arrows" })
    expect(arrows).toHaveAttribute("aria-pressed", "true")
    expect(document.querySelectorAll(".react-flow__edge")).toHaveLength(1)
    await userEvent.click(arrows)
    expect(document.querySelectorAll(".react-flow__edge")).toHaveLength(0)
  })

  it("offer a new service on the ground, which then goes to that spot", async () => {
    const { unmount } = await open("harbor-cafe")
    fireEvent.contextMenu(document.querySelector(".react-flow__pane")!, { clientX: 600, clientY: 400 })
    const menu = await screen.findByRole("menu", { name: "Map" })
    expect(within(menu).getByRole("menuitem", { name: /^Database/ })).toHaveAttribute("href", "/new/database?project=harbor-cafe")
    await userEvent.click(within(menu).getByRole("menuitem", { name: /^Database/ }))
    unmount()
    await backend("/databases", { method: "POST", body: { name: "orders", engine: "postgres", environment_id: "harbor-cafe:production" } })
    await open("harbor-cafe")
    await waitFor(() => expect(api).toHaveBeenCalledWith(PLACES, expect.objectContaining({ method: "PUT" })), { timeout: 3000 })
    const put = api.mock.calls.find(([path]) => path === PLACES)![1].body as { places: { card: string; x: number }[] }
    expect(put.places).toHaveLength(1)
    expect(put.places[0].x).toBeGreaterThan(200)
  })
})

describe("map or list", () => {
  const isMap = () => screen.queryByRole("region", { name: "Map" }) !== null

  it("is a list until somebody chooses the map, which is remembered", async () => {
    browser.cookie = undefined
    await renderServer(await page("harbor-cafe"))
    expect(isMap()).toBe(false)
    const link = screen.getByRole("link", { name: "Map" })
    expect(link).toHaveAttribute("href", "/projects/harbor-cafe/overview?view=map")
    fireEvent.click(link)
    expect(document.cookie).toContain("tetra-overview=map")
  })

  it.each([["list", false], ["map", true]])("is the %s that was chosen last", async (cookie, expected) => {
    browser.cookie = cookie
    await renderServer(await page("harbor-cafe"))
    expect(isMap()).toBe(expected)
  })

  it("shows no map without services", async () => {
    await renderServer(await page("spring-campaign", { view: "map" }))
    expect(isMap()).toBe(false)
    expect(screen.getByText("No app here yet")).toBeInTheDocument()
  })
})
