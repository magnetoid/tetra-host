/** A service's page beside the map. `open` says which service: `app:{name}` or `database:{id}`. */

/** A page of one of the project's services, as the address that shows it beside the map. Null for any other page. */
export function panelAddress(href: string, project: string): string | null {
  if (!href.startsWith("/") || href.startsWith("//")) return null
  const url = new URL(href, "http://panel")
  let parts: string[]
  try {
    parts = url.pathname.split("/").slice(1).map(decodeURIComponent)
  } catch {
    return null
  }
  const [root, slug, kind, name, ...tab] = parts
  if (root !== "projects" || slug !== project || !name) return null
  if (kind !== "apps" && (kind !== "databases" || tab.length > 0)) return null
  const { env, ...rest } = Object.fromEntries(url.searchParams)
  const query = new URLSearchParams({
    ...(env && { env }),
    open: `${kind === "apps" ? "app" : "database"}:${name}`,
    ...(tab.length > 0 && { tab: tab.join("/") }),
    ...rest,
  })
  return `/projects/${encodeURIComponent(project)}/overview?${query}`
}

/** What is open beside the map. Null when nothing is. */
export function opened(open: string | null | undefined): { kind: "app" | "database"; ref: string } | null {
  const [, kind, ref] = /^(app|database):(.+)$/.exec(open ?? "") ?? []
  return ref ? { kind: kind as "app" | "database", ref } : null
}

/** The way back: the service's own page. Null when nothing is open. */
export function pageAddress(search: URLSearchParams, project: string): string | null {
  const { open, tab, view: _, ...rest } = Object.fromEntries(search)
  const found = opened(open)
  if (!found) return null
  const query = new URLSearchParams(rest).toString()
  const page = found.kind === "app" ? `apps/${encodeURIComponent(found.ref)}${tab ? `/${tab}` : ""}` : `databases/${encodeURIComponent(found.ref)}`
  return `/projects/${encodeURIComponent(project)}/${page}${query && `?${query}`}`
}
