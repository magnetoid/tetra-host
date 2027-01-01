import type { StoredProject } from "./store"

export const slugOf = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40)

/** A project with nothing in it yet but its production. */
export function newProject(name: string): StoredProject {
  const slug = slugOf(name) || "project"
  return {
    slug, name, address: `${slug}.example`,
    environments: [{ slug: "production", name: "Production", kind: "production", address: `${slug}.example` }],
    services: [], mainApp: null, deployments: [], next: {}, settings: {}, variables: {},
  }
}
