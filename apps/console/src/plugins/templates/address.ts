const KEPT = ["project", "env", "list", "search", "category"] as const

/** The marketplace's address, or that of one app in it. It keeps the project it was opened from and what was looked at. */
export function marketplaceLink(from: Record<string, string | null | undefined>, app?: string): string {
  const query = new URLSearchParams()
  for (const key of KEPT) if (from[key]) query.set(key, from[key])
  if (app) query.set("app", app)
  const search = query.toString()
  return `/marketplace${search && `?${search}`}`
}
