import { vi } from "vitest"

/** What the tested screen asked the router to do. Mock next/navigation with this module's `mock`. */
export const router = { push: vi.fn(), refresh: vi.fn(), replace: vi.fn() }
export const place = { pathname: "/projects", search: "" }

export class Redirected extends Error {
  constructor(readonly to: string) {
    super(`Redirected to ${to}`)
  }
}

export const mock = {
  useRouter: () => router,
  usePathname: () => place.pathname,
  useSearchParams: () => new URLSearchParams(place.search),
  redirect: (to: string) => {
    throw new Redirected(to)
  },
  unstable_rethrow: (error: unknown) => {
    if (error instanceof Redirected) throw error
  },
}
