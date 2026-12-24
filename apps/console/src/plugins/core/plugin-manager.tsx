"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Switch } from "@/components/ui/switch"
import { canManagePlugins, type Item, type Place, type PluginState, type Role } from "@/contract/plugins"
import { api, reasonOf } from "@/lib/api-client"
import { cn } from "@/lib/cn"

import { PanelMap } from "./panel-map"

type Change = {
  plugin: PluginState
  enabled: boolean
  /** Other plugins that have to change with it. */
  others: PluginState[]
}

const list = new Intl.ListFormat("en", { type: "conjunction" })
const names = (plugins: PluginState[]) => list.format(plugins.map((p) => p.label))

/** Plugins that are on and can't work without `plugin`, directly or through another one. */
function dependents(plugin: PluginState, all: PluginState[]): PluginState[] {
  const found = new Set<PluginState>()
  const visit = (key: string) => {
    for (const p of all) {
      if (p.enabled && p.requires.includes(key) && !found.has(p)) {
        found.add(p)
        visit(p.key)
      }
    }
  }
  visit(plugin.key)
  return [...found]
}

/** Plugins that are off and needed by `plugin`, in the order to switch them on. */
function missing(plugin: PluginState, all: PluginState[]): PluginState[] {
  return plugin.requires
    .flatMap((key) => all.filter((p) => p.key === key && !p.enabled))
    .flatMap((p) => [...missing(p, all), p])
    .filter((p, i, found) => found.indexOf(p) === i)
}

function withChange(states: PluginState[], { plugin, enabled, others }: Change): PluginState[] {
  const keys = new Set([plugin, ...others].map((p) => p.key))
  return states.map((p) => (keys.has(p.key) ? { ...p, enabled } : p))
}

function questionFor({ plugin, enabled, others }: Change, everywhere: boolean): { title: string; text?: string; confirm: string } {
  const verb = enabled ? "Switch on" : "Switch off"
  const text = enabled ? undefined : [plugin, ...others].flatMap((p) => p.pauses || []).join(" ") || undefined
  const reach = everywhere ? " for every team" : ""
  if (others.length === 0) return { title: `${verb} ${plugin.label}${reach}?`, text, confirm: verb }
  const both = others.length === 1 ? "both" : "all"
  const needs = enabled
    ? `${plugin.label} needs ${names(others)}`
    : `${names(others)} ${others.length === 1 ? "needs" : "need"} ${plugin.label}`
  return { title: `${needs}. ${verb} ${both}${reach}?`, text, confirm: `${verb} ${both}` }
}

/** A team's own choice comes with a picture of its panel. The platform's choice holds for every team. */
type Props = { plugins: PluginState[] } & (
  | {
      scope: "team"; items: Record<Place, Item[]>; role: Role
      /** The key of the only one to show, on its own page. */
      only?: string
    }
  | { scope: "platform" }
)

export function PluginManager(props: Props) {
  const { plugins } = props
  const everywhere = props.scope === "platform"
  const only = props.scope === "team" ? props.only : undefined
  const router = useRouter()
  const [seen, setSeen] = useState(plugins)
  /** What the server said last. */
  const [saved, setSaved] = useState(plugins)
  /** Changes the server hasn't answered yet. They are shown as if done. */
  const [waiting, setWaiting] = useState<Change[]>([])
  const [asking, setAsking] = useState<Change | null>(null)
  const [problems, setProblems] = useState<Record<string, string>>({})
  const [pointed, setPointed] = useState<string | null>(null)
  const queue = useRef<Promise<void>>(Promise.resolve())
  const unsaved = useRef(0)

  // The page was read again, so it knows better than what is kept here.
  if (plugins !== seen) {
    setSeen(plugins)
    setSaved(plugins)
  }
  const states = waiting.reduce(withChange, saved)

  const put = (key: string, enabled: boolean, others: string[] = []) =>
    api<PluginState[]>(`${everywhere ? "/admin" : ""}/plugins/${key}`, {
      method: "PUT",
      body: { enabled, ...(others.length > 0 && { with: others }) },
    })

  /** Shows the change at once and saves it after those made before it. */
  function apply(change: Change) {
    setAsking(null)
    setProblems({})
    setWaiting((now) => [...now, change])
    unsaved.current += 1
    queue.current = queue.current.then(() => save(change))
  }

  async function save(change: Change) {
    const { plugin, enabled, others } = change
    let answer: PluginState[] | null = null
    try {
      if (enabled) {
        for (const p of [...others, plugin]) answer = await put(p.key, true)
      } else {
        answer = await put(plugin.key, false, others.map((p) => p.key))
      }
      const changed = enabled ? [...others, plugin] : [plugin, ...others]
      const one = changed.length === 1
      if (enabled) {
        toast(`${names(changed)} ${one ? "is" : "are"} on.`)
      } else {
        toast(`${names(changed)} ${one ? "is off. Its" : "are off. Their"} data is kept.`, {
          action: { label: "Undo", onClick: () => apply({ plugin: changed.at(-1)!, enabled: true, others: changed.slice(0, -1) }) },
        })
      }
    } catch (error) {
      setProblems((now) => ({ ...now, [plugin.key]: reasonOf(error) }))
    }
    if (answer) setSaved(answer)
    setWaiting((now) => now.filter((c) => c !== change))
    unsaved.current -= 1
    if (unsaved.current === 0) router.refresh()
  }

  function flip(plugin: PluginState, enabled: boolean) {
    const change = { plugin, enabled, others: enabled ? missing(plugin, states) : dependents(plugin, states) }
    if (change.others.length > 0 || (!enabled && (everywhere || plugin.pauses))) setAsking(change)
    else apply(change)
  }

  const allowed = everywhere || canManagePlugins(props.role)
  const intro = everywhere
    ? "Switch off a plugin and it disappears for every team. Its data is kept."
    : allowed
      ? "Switch off what you don't use and it leaves the panel. Its data is kept."
      : "Only owners and admins can change plugins."
  return (
    <div className={cn("grid grid-cols-[minmax(0,1fr)] items-start gap-7", !only && "wide:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)] wide:gap-12")}>
      <section>
        {!only && (
          <>
            <h2 className="text-base font-semibold">Plugins</h2>
            <p className="mt-1 mb-4 text-muted-foreground">{intro}</p>
          </>
        )}
        <ul className="border-t border-border">
          {states
            .filter((p) => !p.core && (!only || p.key === only))
            .map((p) => (
              <li
                key={p.key}
                className="flex flex-wrap items-center gap-x-4 border-b border-border px-2 py-3.5 focus-within:bg-sidebar hover:bg-sidebar"
                onMouseEnter={() => setPointed(p.key)}
                onMouseLeave={() => setPointed(null)}
                onFocus={() => setPointed(p.key)}
                onBlur={() => setPointed(null)}
              >
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{p.label}</div>
                  <div className="text-[13px] text-muted-foreground">
                    {only ? (p.enabled ? "On for your team" : "Off for your team") : p.description}
                  </div>
                  {!everywhere && !only && (
                    <Link href={`/settings/plugins/${p.key}`} aria-label={`${p.label} settings`} className="mt-1 inline-block text-[13px] text-link hover:underline">
                      Settings
                    </Link>
                  )}
                  {p.locked && (
                    <div id={`${p.key}-locked`} className="mt-0.5 text-[13px]">Switched off in the server's settings.</div>
                  )}
                </div>
                <Switch
                  aria-label={p.label}
                  checked={p.enabled}
                  disabled={!allowed || p.locked}
                  aria-describedby={p.locked ? `${p.key}-locked` : undefined}
                  onCheckedChange={(enabled) => flip(p, enabled)}
                />
                {problems[p.key] && (
                  <p role="alert" className="mt-1.5 w-full text-[13px] text-status-err">
                    {p.label} wasn't changed. {problems[p.key]}
                  </p>
                )}
              </li>
            ))}
        </ul>
      </section>
      {props.scope === "team" && !only && <PanelMap items={props.items} plugin={pointed} />}
      {asking && (
        <ConfirmDialog open {...questionFor(asking, everywhere)} onConfirm={() => apply(asking)} onClose={() => setAsking(null)} />
      )}
    </div>
  )
}
