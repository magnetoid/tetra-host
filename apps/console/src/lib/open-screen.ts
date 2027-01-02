import { createElement, type ComponentType, type ReactElement } from "react"

import type { NumberSource } from "@/components/project/number-source"
import type { Capabilities, Item, Place } from "@/contract/plugins"
import {
  screenFor,
  type AppScreenProps,
  type DomainScreenProps,
  type GitSource,
  type MenuScreenProps,
  type NewItemProps,
  type ProjectScreenProps,
  type ServicePageProps,
  type ServiceSource,
  type SettingsScreenProps,
  type UseCardProps,
} from "@/plugins/registry"

import { findItem } from "./capabilities"

type ProjectPlace = "project_tabs" | "overview_cards" | "project_settings"
type AppPlace = "app_tabs" | "app_settings" | "app_cards" | "git_settings"

/** The screen at an address, or null when no switched-on plugin has one there. */
export function openScreen(capabilities: Capabilities, place: Exclude<Place, ProjectPlace | AppPlace | "menu" | "new_items" | "domain_tabs" | "service_pages" | "team_settings" | "admin_sections" | "overview_services" | "use_cards" | "project_numbers" | "git_sources">, segment: string): ReactElement | null
export function openScreen(capabilities: Capabilities, place: "team_settings" | "admin_sections", segment: string, props: SettingsScreenProps): ReactElement | null
export function openScreen(capabilities: Capabilities, place: "menu", segment: string, props: MenuScreenProps): ReactElement | null
export function openScreen(capabilities: Capabilities, place: "new_items", segment: string, props: NewItemProps): ReactElement | null
export function openScreen(capabilities: Capabilities, place: "domain_tabs", segment: string, props: DomainScreenProps): ReactElement | null
export function openScreen(capabilities: Capabilities, place: ProjectPlace, segment: string, props: ProjectScreenProps): ReactElement | null
export function openScreen(capabilities: Capabilities, place: AppPlace, segment: string, props: AppScreenProps): ReactElement | null
export function openScreen(capabilities: Capabilities, place: "use_cards", segment: string, props: UseCardProps): ReactElement | null
export function openScreen(capabilities: Capabilities, place: "service_pages", segment: string, props: ServicePageProps): ReactElement | null
export function openScreen(capabilities: Capabilities, place: Place, segment: string, props?: MenuScreenProps | ProjectScreenProps | NewItemProps | DomainScreenProps | ServicePageProps | SettingsScreenProps | UseCardProps) {
  const item = findItem(capabilities, place, segment)
  const Screen = item && (screenFor(place, item.id) as ComponentType<object> | undefined)
  return Screen ? createElement(Screen, props) : null
}

/** What the switched-on plugins count among a project's services, in their order. */
export function serviceSources(capabilities: Capabilities): { item: Item; source: ServiceSource<unknown> }[] {
  return capabilities.items.overview_services.flatMap((item) => {
    const source = screenFor("overview_services", item.id)
    return source ? [{ item, source }] : []
  })
}

/** Where the code of a new app can come from, besides an address. */
export function gitSources(capabilities: Capabilities): { item: Item; source: GitSource }[] {
  return capabilities.items.git_sources.flatMap((item) => {
    const source = screenFor("git_sources", item.id)
    return source ? [{ item, source }] : []
  })
}

/** What the switched-on plugins count for each project, in their order. */
export function numberSources(capabilities: Capabilities): { item: Item; source: NumberSource<unknown> }[] {
  return capabilities.items.project_numbers.flatMap((item) => {
    const source = screenFor("project_numbers", item.id)
    return source ? [{ item, source }] : []
  })
}
