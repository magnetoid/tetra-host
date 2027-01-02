/** `GET /console/projects/{slug}/security`: what to put right, the worst first. */
export type SecurityFound = {
  name: string
  detail: string
  /** The page of this console where it is put right, or "". */
  path: string
}

export type SecurityCheck = {
  id: string
  title: string
  text: string
  /** `unknown`: it couldn't be looked at now. */
  state: "fix" | "ok" | "unknown"
  found: SecurityFound[]
}

export type Security = { checks: SecurityCheck[] }

/** `GET /console/security`: what isn't in order, in the team and in each project that has something. */
export type ToPutRight = {
  team: SecurityCheck[]
  projects: { slug: string; name: string; checks: SecurityCheck[] }[]
}
