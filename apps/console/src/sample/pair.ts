import { PLACES, type PluginManifest } from "@/contract/plugins"

/** For tests: Shop needs Stock. None of the panel's own plugins needs another one today. */
export const PAIR: PluginManifest[] = [["stock", "Stock", []], ["shop", "Shop", ["stock"]]].map(([key, label, requires]) => ({
  key, label, requires, version: "1.0.0", description: "", audience: "team", core: false, pauses: "", settings: [],
  contributes: Object.fromEntries(PLACES.map((place) => [place, []])),
}) as unknown as PluginManifest)
