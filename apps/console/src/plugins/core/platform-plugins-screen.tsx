import type { PluginState } from "@/contract/plugins"
import { api } from "@/lib/api-server"

import { PluginManager } from "./plugin-manager"

/** Which plugins exist for every team. */
export async function PlatformPluginsScreen() {
  return <PluginManager scope="platform" plugins={await api<PluginState[]>("/admin/plugins")} />
}
