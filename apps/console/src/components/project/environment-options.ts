import type { Environment, ProjectDetail } from "@/contract/projects"

const KINDS: Environment["kind"][] = ["production", "staging", "preview"]

/** The environments of a project for its menu, production first. */
export const environmentOptions = ({ environments, environment }: ProjectDetail, hrefFor: (env: string) => string) =>
  [...environments]
    .sort((a, b) => KINDS.indexOf(a.kind) - KINDS.indexOf(b.kind))
    .map((e) => ({
      label: e.kind === "preview" ? `${e.name} (preview)` : e.name,
      href: hrefFor(e.slug),
      current: e.slug === environment.slug,
    }))

/** Those that can hold services of their own. A preview follows its branch. */
export const lasting = (environments: Environment[]) => environments.filter((e) => e.kind !== "preview")

/** The one asked for, else production. */
export const pick = (environments: Environment[], slug?: string) =>
  environments.find((e) => e.slug === slug) ?? environments.find((e) => e.kind === "production") ?? environments[0]
