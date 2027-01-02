/**
 * What a plugin declares, and what the panel gets back. The panel is built from this and
 * nothing else: there is no other way for a plugin to add to a screen.
 */

/** The fixed places a plugin may add to. */
export const PLACES = [
  "menu",
  "project_tabs",
  "overview_services",
  "overview_cards",
  "project_settings",
  /** The page of one app, at /projects/{project}/apps/{app}. */
  "app_tabs",
  "app_settings",
  "app_cards",
  /** What services use, on a project's Overview and an app's, in every environment except previews. */
  "use_cards",
  /** Numbers on Projects: one column of the list, and up to two totals above it. */
  "project_numbers",
  "domain_tabs",
  "team_settings",
  "admin_sections",
  /** The signed-in person's own page, at /account/{segment}. */
  "account_sections",
  "new_items",
  /** The page of one service, at /projects/{project}/{segment}/{service}. */
  "service_pages",
] as const
export type Place = (typeof PLACES)[number]

export type Role = "platform_admin" | "owner" | "admin" | "member"

export type Item = {
  /** `{plugin key}.{segment}`. The segment is the last part of the item's address. */
  id: string
  label: string
  order: number
  description: string
  /** Who may see it. Everyone when empty. */
  roles: Role[]
  /** A tab or a settings section that only makes sense for an app deployed from Git. */
  for_git_apps: boolean
  /** On a service's page: the kind of service it shows. Empty elsewhere. */
  kind: "" | "app" | "database"
  /** On something new: what it is called inside a project. Empty when a project can't hold it. */
  in_project: string
  /** Whether somebody who was given only some projects sees it too: in those they look at, in those whose mail they
   *  look after, or anyway. Empty when they don't. */
  for_limited: "" | "any" | "look" | "mail"
}

/** Something a team may set for a plugin, on the plugin's own page. Values are text. */
export type PluginSetting = {
  key: string
  label: string
  /** The value until the team sets one. */
  default: string
  kind: "choice" | "number" | "time" | "addresses"
  help: string
  choices: { value: string; label: string }[]
  /** For a number. */
  least: number
  most: number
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
  /** Off for everyone until a platform admin switches it on for the platform. */
  starts_off: boolean
  /** What stops or goes on when it is switched off, shown before confirming. Empty when nothing does. */
  pauses: string
  contributes: Record<Place, Item[]>
  settings: PluginSetting[]
}

/** Answer of `GET /meta/capabilities`: only what is on, and only what this person may see. */
export type Capabilities = {
  /** `status` says whether the platform lets the team work. Only an active one can change anything. */
  team: { slug: string; name: string; status: "active" | "pending" | "suspended" | "rejected" }
  person: {
    name: string
    email: string
    role: Role
    /** A `data:` address, "" for none. */
    photo: string
    /** `chosen`: only the projects an owner gave them, to look at or to look after the mail of. */
    reach: "all" | "chosen"
    /** A member who may change mailboxes and forwarding of the whole account. */
    looks_after_mail: boolean
  }
  /** Keys of the plugins that are on, without the core. */
  plugins: string[]
  items: Record<Place, Item[]>
}

/** One entry of `GET /plugins`. */
export type PluginState = Omit<PluginManifest, "starts_off"> & {
  enabled: boolean
  /** Off in the server's settings, so the panel can't switch it on. */
  locked: boolean
}

export function segmentOf(item: Item): string {
  return item.id.slice(item.id.indexOf(".") + 1)
}

/** Plugins are the platform's: nobody else sees or switches them. */
export function canManagePlugins(role: Role): boolean {
  return role === "platform_admin"
}
