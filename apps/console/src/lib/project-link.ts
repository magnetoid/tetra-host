/** The address of a tab, or of a settings section written as "settings/build". Defaults aren't written. */
export function projectLink(
  project: string,
  tab: string,
  { env, app, mainApp, id }: { env?: string; app?: string | null; mainApp?: string | null; id?: string } = {},
): string {
  const query = new URLSearchParams()
  if (env && env !== "production") query.set("env", env)
  if (app && app !== mainApp) query.set("app", app)
  if (id) query.set("id", id)
  const search = query.toString()
  return `/projects/${encodeURIComponent(project)}/${tab}${search && `?${search}`}`
}
