import type { PluginState } from "@/contract/plugins"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import type { SettingsScreenProps } from "../registry"
import { PluginManager } from "./plugin-manager"
import { PluginPage } from "./plugin-page"

export async function PluginsScreen({ rest }: SettingsScreenProps) {
  if (rest) return <PluginPage plugin={rest} />
  const [plugins, capabilities] = await Promise.all([api<PluginState[]>("/plugins"), getCapabilities()])
  return <PluginManager scope="team" plugins={plugins} items={capabilities.items} role={capabilities.person.role} />
}
