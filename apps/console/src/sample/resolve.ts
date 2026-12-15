import { PLACES, type Item, type Place, type PluginManifest, type Role } from "@/contract/plugins"

/** A plugin is on when nobody switched it off and everything it needs is on. Core is always on. */
export function isOn(manifest: PluginManifest, manifests: PluginManifest[], off: ReadonlySet<string>): boolean {
  if (manifest.core) return true
  if (off.has(manifest.key)) return false
  return manifest.requires.every((key) => {
    const needed = manifests.find((m) => m.key === key)
    return needed !== undefined && isOn(needed, manifests, off)
  })
}

export function resolveItems(
  manifests: PluginManifest[],
  off: ReadonlySet<string>,
  role: Role,
): Record<Place, Item[]> {
  const visible = manifests.filter(
    (m) => isOn(m, manifests, off) && (m.audience === "team" || role === "platform_admin"),
  )
  const itemsFor = (place: Place) =>
    visible
      .flatMap((m) => m.contributes[place])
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
