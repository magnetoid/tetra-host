/**
 * What a plugin declares, and what the panel gets back. The panel is built from this and
 * nothing else: there is no other way for a plugin to add to a screen.
 */

/** The fixed places a plugin may add to. */
export const PLACES = [
  "menu",
  "project_tabs",
  "overview_cards",
  "project_settings",
  "team_settings",
  "admin_sections",
  "new_items",
] as const
export type Place = (typeof PLACES)[number]

export type Role = "platform_admin" | "owner" | "admin" | "member"

export type Item = {
  /** `{plugin key}.{segment}`. The segment is the last part of the item's address. */
  id: string
  label: string
  order: number
  description?: string
  /** Who may see it. Everyone when absent. */
  roles?: Role[]
  /** Project settings that only make sense for an app deployed from Git. */
  forGitApps?: boolean
}

export type PluginManifest = {
  key: string
  version: string
  label: string
  description: string
  /** Keys of plugins this one can't work without. */
  requires: string[]
  audience: "team" | "platform_admin"
  /** Core can't be switched off. */
  core: boolean
  contributes: Partial<Record<Place, Item[]>>
}

/** Answer of `GET /meta/capabilities`: only what is on, and only what this person may see. */
export type Capabilities = {
  team: { slug: string; name: string }
  person: { name: string; email: string; role: Role }
  items: Record<Place, Item[]>
}

/** One entry of `GET /plugins`. */
export type PluginState = PluginManifest & {
  enabled: boolean
  /** What stops when it is switched off, shown before confirming. Null when nothing does. */
  pauses: string | null
}

export function segmentOf(item: Item): string {
  return item.id.slice(item.id.indexOf(".") + 1)
}

/** Owners and admins of a team may switch its plugins. */
export function canManagePlugins(role: Role): boolean {
  return role !== "member"
}
