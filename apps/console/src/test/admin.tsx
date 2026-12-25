import type { Mock } from "vitest"

import AdminSectionPage from "@/app/(console)/admin/[section]/page"
import AdminAccountPage from "@/app/(console)/admin/accounts/[slug]/page"
import { Toaster } from "@/components/ui/toaster"
import type { Capabilities, Role } from "@/contract/plugins"
import { ApiError } from "@/lib/errors"
import { handle } from "@/sample/backend"
import { createStore, type Store } from "@/sample/store"

import { renderServer } from "./render-server"

/** What the tests of Platform admin's screens may change. */
export const stage: { store: Store; role: Role; refused: string; answer: (path: string, body: unknown) => unknown } = {
  store: createStore(new Date()),
  role: "platform_admin",
  /** The start of the paths that fail. None when empty. */
  refused: "",
  /** Changes what is answered. */
  answer: (_, body) => body,
}

/** Lets the mocks of both `api`s answer from one fresh sample store. */
export function setStage(...mocks: Mock[]) {
  Object.assign(stage, { store: createStore(new Date()), role: "platform_admin", refused: "", answer: (_: string, body: unknown) => body })
  const ask = async (path: string, init: { method?: string; body?: unknown } = {}) => {
    if (stage.refused && path.startsWith(stage.refused)) throw new ApiError(502, { detail: "Down" })
    const answer = handle(stage.store, init.method ?? "GET", path, init.body, new Date())
    if (answer.status >= 400) throw new ApiError(answer.status, answer.body)
    const body = structuredClone(answer.body)
    if (path === "/meta/capabilities") (body as Capabilities).person.role = stage.role
    return stage.answer(path, body)
  }
  for (const mock of mocks) mock.mockReset().mockImplementation(ask)
}

/** Opens /admin/{section}. */
export async function openAdmin(section: string) {
  await renderServer(<>{await AdminSectionPage({ params: Promise.resolve({ section }) })}<Toaster /></>)
}

/** Opens /admin/accounts/{slug}. */
export async function openAccount(slug: string) {
  await renderServer(<>{await AdminAccountPage({ params: Promise.resolve({ slug }) })}<Toaster /></>)
}
