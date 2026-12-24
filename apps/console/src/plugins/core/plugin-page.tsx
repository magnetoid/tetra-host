import { ChevronLeft } from "lucide-react"
import Link from "next/link"
import { notFound } from "next/navigation"
import type { ReactNode } from "react"

import { SettingsForm, type Field } from "@/components/project/settings-form"
import { canManagePlugins, segmentOf, type Item, type Place, type PluginSetting, type PluginState } from "@/contract/plugins"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import { PLACES } from "./panel-map"
import { PluginManager } from "./plugin-manager"

/** Places with an address that needs no project. */
const ADDRESS: Partial<Record<Place, string>> = { menu: "", team_settings: "/settings", account_sections: "/account" }
const WHERE: [Place, string][] = [...PLACES, ["account_sections", "Your account"]]

/** Everything about one plugin for the team: its switch, its settings and where it is in the panel. */
export async function PluginPage({ plugin: key }: { plugin: string }) {
  const [plugins, { items, person }] = await Promise.all([api<PluginState[]>("/plugins"), getCapabilities()])
  const plugin = plugins.find((p) => p.key === key)
  if (!plugin) notFound()
  const values = await api<Record<string, string>>(`/plugins/${encodeURIComponent(key)}/settings`)
  const mine = WHERE.flatMap(([place, name]) => {
    const own = items[place].filter((item) => item.id.startsWith(`${key}.`))
    return own.length ? [{ place, name, own }] : []
  })
  return (
    <div className="grid max-w-[640px] gap-8">
      <header>
        <Link href="/settings/plugins" className="inline-flex items-center gap-1 text-[13px] text-muted-foreground hover:text-foreground">
          <ChevronLeft aria-hidden="true" className="size-3.5" /> All plugins
        </Link>
        <h2 className="mt-2 text-xl font-semibold">{plugin.label}</h2>
        <p className="mt-1 mb-4 text-muted-foreground">{plugin.description}</p>
        <PluginManager scope="team" plugins={plugins} items={items} role={person.role} only={key} />
      </header>
      <Part title="Settings">
        <Settings plugin={plugin} values={values} mayChange={canManagePlugins(person.role)} />
      </Part>
      {mine.length > 0 && (
        <Part title="Where it is">
          <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[180px_minmax(0,1fr)]">
            {mine.map(({ place, name, own }) => (
              <div key={place} className="contents">
                <dt className="text-muted-foreground">{name}</dt>
                <dd className="flex flex-wrap gap-x-4">{own.map((item) => <Place key={item.id} place={place} item={item} />)}</dd>
              </div>
            ))}
          </dl>
        </Part>
      )}
    </div>
  )
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-3 text-base font-semibold">{title}</h3>
      {children}
    </section>
  )
}

function Place({ place, item }: { place: Place; item: Item }) {
  const before = ADDRESS[place]
  if (before === undefined) return <span>{item.label}</span>
  return <Link href={`${before}/${segmentOf(item)}`} className="text-link hover:underline">{item.label}</Link>
}

function Settings({ plugin, values, mayChange }: { plugin: PluginState; values: Record<string, string>; mayChange: boolean }) {
  const { settings, label } = plugin
  if (settings.length === 0) return <p className="text-muted-foreground">{label} has nothing to set besides its switch.</p>
  if (!plugin.enabled) return <p className="text-muted-foreground">Switch {label} on to change its settings. They are kept while it is off.</p>
  if (!mayChange) {
    return (
      <>
        <p className="mb-3 text-muted-foreground">Only owners and admins can change these.</p>
        <dl className="grid gap-3">
          {settings.map((s) => (
            <div key={s.key}>
              <dt className="text-muted-foreground">{s.label}</dt>
              <dd>{s.choices.find((c) => c.value === values[s.key])?.label ?? (values[s.key] || "None")}</dd>
            </div>
          ))}
        </dl>
      </>
    )
  }
  return <SettingsForm path={`/plugins/${plugin.key}/settings`} fields={settings.map(asField)} values={values} />
}

const asField = ({ key, label, help, kind, choices }: PluginSetting): Field => ({
  name: key, label, ...(help && { help }),
  ...(kind === "choice" ? { options: choices } : { type: kind === "addresses" ? "text" : kind }),
})
