import { act, cleanup, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { Toaster } from "@/components/ui/toaster"
import type { ProjectDetail, Variables } from "@/contract/projects"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { appTab } from "@/test/app-pages"
import { router } from "@/test/navigation"
import { renderServer, settled } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))
const told = vi.hoisted(() => ({ variables: {} as object, busy: "" }))
vi.mock("@/lib/api-server", async (original) => {
  const real = await original<typeof import("@/lib/api-server")>()
  return {
    ...real,
    api: async (path: string, init?: object) => {
      const answer = await real.api<{ services?: object[] }>(path, init)
      if (told.busy && answer.services) return { ...answer, services: answer.services.map((s) => ({ ...s, busy: told.busy })) }
      return path.includes("/variables?") ? { ...answer, ...told.variables } : answer
    },
  }
})

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  Object.assign(told, { variables: {}, busy: "" })
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
})

async function open(project: string, search: Record<string, string> = {}) {
  const page = await appTab(project, "variables", search)
  return renderServer(<>{page}<Toaster /></>)
}
const rows = () =>
  within(screen.getByRole("list", { name: "Variables" })).getAllByRole("listitem").map((l) => l.textContent!.replace(/EditDelete$/, ""))
const sent = () => api.mock.calls.filter(([, init]) => init).map(([path, init]) => [init.method, path, init.body])
/** The page as it is after it was read again, as it is every half minute. */
const again = async ({ rerender }: Awaited<ReturnType<typeof open>>) =>
  rerender(await settled(<>{await appTab("harbor-cafe", "variables")}<Toaster /></>))
const PATH = "/console/projects/harbor-cafe/variables"
const QUERY = "?env=production&app=web"

it("lists them without showing a secret", async () => {
  await open("harbor-cafe")
  expect(rows()).toEqual(["DATABASE_URL${{database.url}}", "MAIL_PASSWORDSecret, not shown", "SITE_NAMEHarbor Cafe"])
})

it("adds one, with a service picked from the list", async () => {
  await open("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: "Add variable" }))
  await userEvent.type(screen.getByLabelText("Name"), "2ND")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(screen.getByRole("alert")).toHaveTextContent("don't start with a digit")
  await userEvent.clear(screen.getByLabelText("Name"))
  await userEvent.type(screen.getByLabelText("Name"), "SITE_NAME")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(screen.getByRole("alert")).toHaveTextContent("There is already a variable named SITE_NAME.")
  expect(api).not.toHaveBeenCalled()
  await userEvent.clear(screen.getByLabelText("Name"))
  await userEvent.type(screen.getByLabelText("Name"), "DB_HOST")
  await userEvent.click(screen.getByRole("button", { name: "Use a service" }))
  await userEvent.click(await screen.findByRole("menuitem", { name: "database host" }))
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  await waitFor(() => expect(rows()).toContain("DB_HOST${{database.host}}"))
  expect(sent()).toEqual([
    ["PUT", PATH + QUERY, { variables: [{ key: "DB_HOST", value: "${{database.host}}", secret: false }] }],
  ])
  expect(screen.getByText("DB_HOST is saved. It counts from the next deployment.")).toBeInTheDocument()
  // Or a reading of the page that was on its way would take it off the screen again.
  expect(router.refresh).toHaveBeenCalledTimes(1)
  expect(screen.queryByLabelText("Name")).not.toBeInTheDocument()
})

it("replaces a secret without ever showing the old one", async () => {
  await open("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: "Edit MAIL_PASSWORD" }))
  expect(screen.getByLabelText("New value")).toHaveValue("")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(screen.getByRole("alert")).toHaveTextContent("Type the new value.")
  await userEvent.type(screen.getByLabelText("New value"), "changed")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  await waitFor(() => expect(screen.queryByLabelText("New value")).not.toBeInTheDocument())
  expect(sent()[0][2]).toEqual({ variables: [{ key: "MAIL_PASSWORD", value: "changed", secret: true }] })
  expect(rows()).toContain("MAIL_PASSWORDSecret, not shown")
})

it("takes many at once, as secrets unless told otherwise", async () => {
  await open("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: "Paste many" }))
  const box = screen.getByLabelText("Paste your .env file")
  await userEvent.click(box)
  await userEvent.paste("A=1\nnonsense")
  await userEvent.click(screen.getByRole("button", { name: "Save all" }))
  expect(screen.getByRole("alert")).toHaveTextContent("Line 2 has no = in it.")
  await userEvent.clear(box)
  await userEvent.paste("A=1\nSITE_NAME=Other")
  await userEvent.click(screen.getByRole("button", { name: "Save all" }))
  await waitFor(() => expect(rows()).toEqual([
    "ASecret, not shown", "DATABASE_URL${{database.url}}", "MAIL_PASSWORDSecret, not shown", "SITE_NAMESecret, not shown",
  ]))
})

it("asks before deleting one, and keeps what was typed when saving fails", async () => {
  await open("harbor-cafe")
  await userEvent.click(screen.getByRole("button", { name: "Delete SITE_NAME" }))
  await userEvent.click(within(screen.getByRole("alertdialog", { name: "Delete SITE_NAME?" })).getByRole("button", { name: "Delete" }))
  await waitFor(() => expect(rows()).toHaveLength(2))
  expect(sent()).toEqual([["DELETE", `${PATH}/SITE_NAME${QUERY}`, undefined]])
  api.mockRejectedValue(new Error("offline"))
  await userEvent.click(screen.getByRole("button", { name: "Edit DATABASE_URL" }))
  await userEvent.type(screen.getByLabelText("Value"), "x")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("The server didn't answer.")
  expect(screen.getByLabelText("Value")).toHaveValue("${{database.url}}x")
})

describe("changes that wait", () => {
  const WAIT = "Your changes wait. The app gets them with its next deployment, not with a restart."
  const apply = () => screen.queryByRole("button", { name: "Apply changes" })
  const siteName = async (value: string) => {
    await userEvent.click(screen.getByRole("button", { name: "Edit SITE_NAME" }))
    await userEvent.clear(screen.getByLabelText("Value"))
    await userEvent.type(screen.getByLabelText("Value"), value)
    await userEvent.click(screen.getByRole("button", { name: "Save" }))
    await waitFor(() => expect(screen.queryByLabelText("Value")).not.toBeInTheDocument())
  }
  const answers = (how: Partial<Variables>) => {
    told.variables = how
    return open("harbor-cafe")
  }

  it("are applied with the version that is live, not with newer code", async () => {
    await open("harbor-cafe")
    expect(screen.queryByText(WAIT)).not.toBeInTheDocument()
    expect(apply()).not.toBeInTheDocument()
    await siteName("Cafe")
    expect(screen.getByText(WAIT)).toBeInTheDocument()
    await userEvent.click(apply()!)
    const { live } = await backend<ProjectDetail>("/console/projects/harbor-cafe")
    expect(sent().at(-1)).toEqual(["POST", "/console/projects/harbor-cafe/deploy", { env: "production", app: "web", commit: live!.commit }])
    await waitFor(() => expect(router.push).toHaveBeenCalledWith(expect.stringMatching(/apps\/web\/deployments\?id=/)))
  })

  it("are applied with the version that is live when the button is pressed", async () => {
    await answers({ waiting: true, applies: "aaa1111" })
    told.variables = { waiting: true, applies: "bbb2222" }
    await userEvent.click(apply()!)
    expect(sent()).toEqual([["POST", "/console/projects/harbor-cafe/deploy", { env: "production", app: "web", commit: "bbb2222" }]])
  })

  it("aren't applied when a deployment has brought them meanwhile", async () => {
    await answers({ waiting: true, applies: "aaa1111" })
    told.variables = { waiting: false, applies: "" }
    await userEvent.click(apply()!)
    expect(await screen.findByText("The app has your changes already.")).toBeInTheDocument()
    expect(screen.queryByText(WAIT)).not.toBeInTheDocument()
    expect(sent()).toEqual([])
    expect(router.push).not.toHaveBeenCalled()
    // The button that was pressed is gone, and the keyboard goes on from the heading.
    expect(screen.getByRole("heading", { name: "Variables" })).toHaveFocus()
  })

  it("are applied once, however often the button is clicked until the deployment is there", async () => {
    const { live } = await backend<ProjectDetail>("/console/projects/harbor-cafe")
    await answers({ waiting: true, applies: live!.commit })
    const waiting: (() => void)[] = []
    api.mockImplementation(async (path: string, init?: object) => {
      await new Promise<void>((resolve) => waiting.push(resolve))
      return backend(path, init)
    })
    await userEvent.dblClick(apply()!)
    expect(waiting).toHaveLength(1)
    await act(async () => waiting[0]())
    await waitFor(() => expect(waiting).toHaveLength(2))
    expect(apply()).toBeDisabled()
    await userEvent.click(apply()!)
    await act(async () => waiting[1]())
    await waitFor(() => expect(router.push).toHaveBeenCalledTimes(1))
    expect(api).toHaveBeenCalledTimes(2)
  })

  it("stay when nobody can say what is live now, with the reason", async () => {
    await answers({ waiting: true, applies: "aaa1111" })
    api.mockRejectedValueOnce(new Error("offline"))
    await userEvent.click(apply()!)
    expect(await screen.findByText("The server didn't answer. Check your connection and try again.")).toBeInTheDocument()
    expect(sent()).toEqual([])
    expect(apply()).toBeEnabled()
  })

  it("are no longer mentioned once the page is read again after they came", async () => {
    const shown = await answers({ waiting: true, applies: "aaa1111" })
    told.variables = { waiting: false, applies: "" }
    await again(shown)
    expect(screen.queryByText(WAIT)).not.toBeInTheDocument()
  })

  it("don't once they are taken back", async () => {
    await open("harbor-cafe")
    await siteName("Cafe")
    await siteName("Harbor Cafe")
    expect(screen.queryByText(WAIT)).not.toBeInTheDocument()
  })

  it("need Deploy when the commit that is live can't be built again", async () => {
    await answers({ waiting: true, applies: "" })
    expect(screen.getByText(`${WAIT} Only Deploy brings them, with the newest code.`)).toBeInTheDocument()
    expect(apply()).not.toBeInTheDocument()
  })

  it("aren't claimed when nobody knows, but can be applied", async () => {
    await answers({ waiting: null, applies: "abc123" })
    expect(screen.queryByText(WAIT)).not.toBeInTheDocument()
    expect(screen.getByText(/^If you changed something/)).toBeInTheDocument()
    expect(apply()).toBeInTheDocument()
  })

  it("aren't mentioned when nobody knows and nothing can be done", async () => {
    await answers({ waiting: null, applies: "" })
    expect(screen.queryByText(/^If you changed something/)).not.toBeInTheDocument()
    expect(apply()).not.toBeInTheDocument()
  })

  it("name the ones to enter again, and nothing can be applied before", async () => {
    await answers({ waiting: null, applies: "", unreadable: ["MAIL_PASSWORD"] })
    expect(screen.getByText("The panel can't read or fill in MAIL_PASSWORD. Enter it again, or the next deployment fails.")).toBeInTheDocument()
    expect(rows()[1]).toBe("MAIL_PASSWORDCan't be read. Enter it again.")
    expect(apply()).not.toBeInTheDocument()
    cleanup()
    // What it refers to is gone, so its own value can still be seen.
    await answers({ waiting: null, applies: "", unreadable: ["DATABASE_URL", "MAIL_PASSWORD"] })
    expect(screen.getByText(/read or fill in DATABASE_URL and MAIL_PASSWORD. Enter them again/)).toBeInTheDocument()
    expect(rows()[0]).toBe("DATABASE_URL${{database.url}}")
  })
})

describe("when the page is read again", () => {
  const known = async () => (await backend<Variables>(PATH + QUERY)).variables

  it("shows what somebody else changed", async () => {
    const shown = await open("harbor-cafe")
    told.variables = { variables: [{ key: "SITE_NAME", value: "Theirs", secret: false }] }
    await again(shown)
    expect(rows()).toEqual(["SITE_NAMETheirs"])
  })

  it("keeps what is typed into an open form", async () => {
    const shown = await open("harbor-cafe")
    await userEvent.click(screen.getByRole("button", { name: "Add variable" }))
    await userEvent.type(screen.getByLabelText("Name"), "GREETING")
    await userEvent.type(screen.getByLabelText("Value"), "hel")
    told.variables = { variables: (await known()).slice(1) }
    await again(shown)
    expect(rows()).toHaveLength(2)
    expect(screen.getByLabelText("Name")).toHaveValue("GREETING")
    expect(screen.getByLabelText("Value")).toHaveValue("hel")
    expect(screen.getByLabelText("Value")).toHaveFocus()
  })

  it("keeps the form of a variable that somebody else changed or deleted", async () => {
    const shown = await open("harbor-cafe")
    await userEvent.click(screen.getByRole("button", { name: "Edit SITE_NAME" }))
    await userEvent.type(screen.getByLabelText("Value"), " and bar")
    const others = (await known()).filter((v) => v.key !== "SITE_NAME")
    for (const variables of [[...others, { key: "SITE_NAME", value: "Theirs", secret: false }], others, []]) {
      told.variables = { variables }
      await again(shown)
      expect(screen.getByLabelText("Value")).toHaveValue("Harbor Cafe and bar")
      expect(screen.getByLabelText("Value")).toHaveFocus()
    }
    told.variables = {}
    await userEvent.click(screen.getByRole("button", { name: "Save" }))
    await waitFor(() => expect(rows()).toContain("SITE_NAMEHarbor Cafe and bar"))
  })

  it.each([["every half minute", "", 30], ["every few seconds while a new version is on its way", "deploying", 3]])("that is %s", async (_, busy, seconds) => {
    vi.useFakeTimers()
    told.busy = busy
    await open("harbor-cafe")
    await act(() => vi.advanceTimersByTimeAsync((seconds - 1) * 1000))
    expect(router.refresh).not.toHaveBeenCalled()
    await act(() => vi.advanceTimersByTimeAsync(1000))
    expect(router.refresh).toHaveBeenCalledTimes(1)
  })
})

it("only shows them in a preview, and not at all for an imported app", async () => {
  const { unmount } = await open("harbor-cafe", { env: "new-menu" })
  expect(rows()).toHaveLength(3)
  expect(screen.getByText(
    "A preview uses the variables of its app. Change them in Production. The preview gets changes with its next deployment.",
  )).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: /Edit|Add|Paste/ })).not.toBeInTheDocument()
  unmount()
  await open("old-journal")
  expect(screen.getByText(/can't be changed here yet/)).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "Add variable" })).not.toBeInTheDocument()
})
