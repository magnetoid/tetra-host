import { PLACES, type Item, type Place, type PluginManifest, type Role } from "@/contract/plugins"

import { MANIFESTS } from "./manifests"
import type { Store } from "./store"

export type Scope = "team" | "platform"

/** A plugin is on when nobody switched it off and everything it needs is on. Core is always on. */
export function isOn(manifest: PluginManifest, manifests: PluginManifest[], off: ReadonlySet<string>): boolean {
  if (manifest.core) return true
  if (off.has(manifest.key)) return false
  return manifest.requires.every((key) => {
    const needed = manifests.find((m) => m.key === key)
    return needed !== undefined && isOn(needed, manifests, off)
  })
}

/** What is off for the signed-in team, or for everyone. */
export const offFor = (store: Store, scope: Scope): ReadonlySet<string> =>
  scope === "platform" ? store.offEverywhere : new Set([...store.offEverywhere, ...store.off])

/** For the signed-in team, or for another account, which has switched nothing off itself. */
export function isPluginOn(store: Store, key: string, team = store.team.slug): boolean {
  const manifest = MANIFESTS.find((m) => m.key === key)
  return manifest !== undefined && isOn(manifest, MANIFESTS, offFor(store, team === store.team.slug ? "team" : "platform"))
}

/** `off` is everything that is off for the team, `offEverywhere` only what the platform switched off. `limited` is for somebody
 *  who was given only some projects. */
export function resolveItems(
  manifests: PluginManifest[],
  off: ReadonlySet<string>,
  role: Role,
  offEverywhere: ReadonlySet<string> = new Set(),
  limited = false,
): Record<Place, Item[]> {
  const isVisible = (m: PluginManifest, place: Place) =>
    // Platform work doesn't depend on what the admin's own team switched off.
    place === "admin_sections" || m.audience === "platform_admin"
      ? role === "platform_admin" && isOn(m, manifests, offEverywhere)
      : isOn(m, manifests, off)
  const itemsFor = (place: Place) =>
    manifests
      .filter((m) => isVisible(m, place))
      .flatMap((m) => m.contributes[place])
      .filter((item) => !limited || item.for_limited)
      .filter((item) => item.roles.length === 0 || item.roles.includes(role))
      .sort((a, b) => a.order - b.order)
  return Object.fromEntries(PLACES.map((place) => [place, itemsFor(place)])) as Record<Place, Item[]>
}

/** Plugins that are on now and would stop working without `key`. */
export function dependentsOf(
  key: string,
  manifests: PluginManifest[],
  off: ReadonlySet<string>,
): PluginManifest[] {
  const without = new Set([...off, key])
  return manifests.filter(
    (m) => m.key !== key && isOn(m, manifests, off) && !isOn(m, manifests, without),
  )
}
