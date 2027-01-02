import { Blocks, type LucideIcon } from "lucide-react"
import type { ComponentType, ReactNode } from "react"

import type { NumberSource } from "@/components/project/number-source"
import type { PluginCards, ServiceRow } from "@/components/project/service-group"
import type { DomainEntry } from "@/contract/domains"
import type { Place, Role } from "@/contract/plugins"
import type { ProjectDetail, Service } from "@/contract/projects"

import * as addons from "./addons"
import * as ai from "./ai"
import * as analytics from "./analytics"
import * as backups from "./backups"
import * as core from "./core"
import * as cron from "./cron"
import * as crowdsec from "./crowdsec"
import * as databases from "./databases"
import * as domains from "./domains"
import * as errors from "./errors"
import * as mail from "./mail"
import * as mcp from "./mcp"
import * as panelMail from "./panel-mail"
import * as previews from "./previews"
import * as security from "./security"
import * as storage from "./storage"
import * as templates from "./templates"
import * as uptime from "./uptime"
import * as usage from "./usage"

export type ProjectScreenProps = {
  project: ProjectDetail
  /** The app this screen is about. Null when the environment has none. */
  app: string | null
  searchParams: Record<string, string | undefined>
  /** What plugins add to Overview. Passed in because a plugin can't reach other plugins. */
  cards?: ReactNode
  /** What services use, which is also there where the other cards aren't. */
  useCards?: ReactNode
  /** On Overview: the groups of services that plugins add. */
  pluginServices?: ReactNode
  /** Reads the same as cards of the map, one promise for each plugin. */
  pluginCards?: () => Promise<PluginCards | null>[]
  /** On Security: what plugins say about this project. */
  securityCards?: ReactNode
  /** The pages of the service that is open beside the map. */
  panel?: ReactNode
}

/** Anything on the page of one app. `cards` and `useCards` are for its Overview only. */
export type AppScreenProps = ProjectScreenProps & { app: string; service: Service }

/** What services use: all of an environment, or `app` alone. */
export type UseCardProps = { project: ProjectDetail; app?: string }

/** A screen of the menu on the left. */
export type MenuScreenProps = {
  searchParams: Record<string, string | undefined>
  /** On Security: what other plugins add to it. Passed in because a plugin can't reach other plugins. */
  security?: SecurityParts
}

export type SecurityParts = {
  tabs: { segment: string; label: string }[]
  /** The tab that the address names, or null on Overview. */
  open: ReactNode
  cards: ReactNode
}

/** A card on Security, or about one project on its Security tab. */
export type SecurityCardProps = { project?: ProjectDetail; searchParams: Record<string, string | undefined> }

export type DomainScreenProps = {
  domain: DomainEntry
  /** Services that don't answer now, so that what `domain` lacks may only be unknown. */
  silent: string[]
  role: Role
  searchParams: Record<string, string | undefined>
}

/** One service's page. `id` is the service's `ref`: a database's id, or an app's name. */
export type ServicePageProps = ProjectScreenProps & { id: string }

/**
 * Where the new thing goes, when it was started from inside a project. `searchParams` holds the
 * rest of the page's address, such as the domain a mailbox was started from.
 */
export type NewItemProps = { project?: string; env?: string; searchParams?: Record<string, string | undefined> }

/** `rest` is what follows the section in the address: /settings/{section}/{rest}, or /admin/{section}/{rest}. */
export type SettingsScreenProps = { rest?: string }

/** What a plugin counts among a project's services. The list and the map on Overview show the same rows. */
export type ServiceSource<T> = {
  /** Where the panel reads them, for a project in production. */
  path(project: ProjectDetail): string
  rows(data: T, project: ProjectDetail): ServiceRow[]
  /** What to show when there are none. */
  none(project: ProjectDetail): ReactNode
  icon: LucideIcon
  /** Whether each is a card on the map too. */
  onMap: boolean
}

/** A plugin's screens, by place and item id. */
export type Screens = {
  menu?: Record<string, ComponentType<MenuScreenProps>>
  team_settings?: Record<string, ComponentType<SettingsScreenProps>>
  admin_sections?: Record<string, ComponentType<SettingsScreenProps>>
  account_sections?: Record<string, ComponentType>
  new_items?: Record<string, ComponentType<NewItemProps>>
  project_tabs?: Record<string, ComponentType<ProjectScreenProps>>
  overview_services?: Record<string, ServiceSource<unknown>>
  overview_cards?: Record<string, ComponentType<ProjectScreenProps>>
  project_settings?: Record<string, ComponentType<ProjectScreenProps>>
  app_tabs?: Record<string, ComponentType<AppScreenProps>>
  app_settings?: Record<string, ComponentType<AppScreenProps>>
  app_cards?: Record<string, ComponentType<AppScreenProps>>
  use_cards?: Record<string, ComponentType<UseCardProps>>
  project_numbers?: Record<string, NumberSource<unknown>>
  domain_tabs?: Record<string, ComponentType<DomainScreenProps>>
  service_pages?: Record<string, ComponentType<ServicePageProps>>
  security_tabs?: Record<string, ComponentType<MenuScreenProps>>
  security_cards?: Record<string, ComponentType<SecurityCardProps>>
}

/** The only file that knows which plugin folders exist. */
const PLUGINS: Record<string, { screens: Screens; icons?: Record<string, LucideIcon> }> = {
  addons, ai, analytics, backups, core, cron, crowdsec, databases, domains, errors, mail, mcp, "panel-mail": panelMail, previews, security, storage, templates,
  uptime, usage,
}

/** The icon beside an item of the menu, from its plugin's `icons`. */
export function iconFor(id: string): LucideIcon {
  const icons = PLUGINS[id.slice(0, id.indexOf("."))]?.icons
  if (icons && Object.hasOwn(icons, id)) return icons[id]
  console.error(`No icon for "${id}". Add it to "icons" in its plugin's index.ts.`)
  return Blocks
}

/** The screen behind an item. An item without one is left out of the panel and reported. */
export function screenFor<P extends Place>(place: P, id: string): NonNullable<Screens[P]>[string] | undefined {
  const key = id.slice(0, id.indexOf("."))
  const screens = PLUGINS[key]?.screens[place]
  if (screens && Object.hasOwn(screens, id)) return screens[id] as NonNullable<Screens[P]>[string]
  console.error(`No screen for "${id}" in "${place}". Add it to src/plugins/${key}/index.ts.`)
  return undefined
}
