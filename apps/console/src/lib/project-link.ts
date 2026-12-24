/** The address of a tab of an app, or of a section of its settings. The app is always named, the main one too. */
export function appLink(
  project: string,
  app: string,
  tab: string,
  { env, id, level }: { env?: string; id?: string; level?: "error" } = {},
): string {
  const query = new URLSearchParams()
  if (env && env !== "production") query.set("env", env)
  if (id) query.set("id", id)
  if (level) query.set("level", level)
  const search = query.toString()
  return `/projects/${encodeURIComponent(project)}/apps/${encodeURIComponent(app)}/${tab}${search && `?${search}`}`
}

/** The address of a tab, or of a settings section written as "settings/build". Defaults aren't written. */
export function projectLink(
  project: string,
  tab: string,
  { env, app, mainApp, id, view }: { env?: string; app?: string | null; mainApp?: string | null; id?: string; view?: string } = {},
): string {
  const query = new URLSearchParams()
  if (env && env !== "production") query.set("env", env)
  if (app && app !== mainApp) query.set("app", app)
  if (id) query.set("id", id)
  if (view) query.set("view", view)
  const search = query.toString()
  return `/projects/${encodeURIComponent(project)}/${tab}${search && `?${search}`}`
}
