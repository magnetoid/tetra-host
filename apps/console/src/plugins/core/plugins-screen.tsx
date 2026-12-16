import type { PluginState } from "@/contract/plugins"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import { PluginManager } from "./plugin-manager"

export async function PluginsScreen() {
  const [plugins, capabilities] = await Promise.all([api<PluginState[]>("/plugins"), getCapabilities()])
  return <PluginManager scope="team" plugins={plugins} items={capabilities.items} role={capabilities.person.role} />
}
