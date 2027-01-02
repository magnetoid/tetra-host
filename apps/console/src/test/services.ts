import type { Problem, ProjectDetail, Service } from "@/contract/projects"

export const app = (more: Partial<Service> = {}): Service => ({
  id: "s1", kind: "app", name: "website", ref: "website", detail: "App from Git", state: "running", address: "shop.example",
  origin: "git", everRan: true, deploying: false, coming: null, crashing: false, liveSince: "2026-12-24T09:00:00Z", busy: null, problems: [], ...more,
})
export const database = (more: Partial<Service> = {}): Service => app({
  id: "s2", kind: "database", name: "main-db", ref: "db-1", detail: "Postgres 17", address: null, origin: null, liveSince: null, ...more,
})
/** Something that is wrong now. */
export const now = (what: string): Problem => ({ what, at: null, deployment: "", still: null })
export const buildFailed = (more: Partial<Problem> = {}): Problem => ({
  what: "Build failed", at: "2026-12-29T14:05:09Z", deployment: "d9", still: "2026-12-20T09:00:00Z", ...more,
})

const environment = { id: "e1", slug: "production", name: "Production", kind: "production" as const }
export const project = (services: Service[], more: Partial<ProjectDetail> = {}): ProjectDetail => ({
  slug: "shop", name: "Shop", environments: [environment], environment, address: "shop.example", services,
  mainApp: services.find((s) => s.kind === "app")?.name ?? null, live: null, keptData: [], access: "all", ...more,
})
