"use client"

import { useRouter } from "next/navigation"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Switch } from "@/components/ui/switch"
import { canManagePlugins, type Item, type Place, type PluginState, type Role } from "@/contract/plugins"
import { api, reasonOf } from "@/lib/api-client"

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

function questionFor({ plugin, enabled, others }: Change): { title: string; text?: string; confirm: string } {
  const verb = enabled ? "Switch on" : "Switch off"
  const text = enabled ? undefined : [plugin, ...others].flatMap((p) => p.pauses ?? []).join(" ") || undefined
  if (others.length === 0) return { title: `${verb} ${plugin.label}?`, text, confirm: verb }
  const both = others.length === 1 ? "both" : "all"
  const needs = enabled
    ? `${plugin.label} needs ${names(others)}`
    : `${names(others)} ${others.length === 1 ? "needs" : "need"} ${plugin.label}`
  return { title: `${needs}. ${verb} ${both}?`, text, confirm: `${verb} ${both}` }
}

export function PluginManager({
  plugins,
  items,
  role,
}: {
  plugins: PluginState[]
  items: Record<Place, Item[]>
  role: Role
}) {
  const router = useRouter()
  const [seen, setSeen] = useState(plugins)
  const [states, setStates] = useState(plugins)
  const [asking, setAsking] = useState<Change | null>(null)
  const [problem, setProblem] = useState<{ key: string; reason: string } | null>(null)
  const [pointed, setPointed] = useState<string | null>(null)
  const busy = useRef(false)

  // The page was read again, so it knows better than what is kept here.
  if (plugins !== seen) {
    setSeen(plugins)
    setStates(plugins)
  }

  const put = (key: string, enabled: boolean, others: string[] = []) =>
    api<PluginState[]>(`/plugins/${key}`, {
      method: "PUT",
      body: { enabled, ...(others.length > 0 && { with: others }) },
    })

  async function apply({ plugin, enabled, others }: Change) {
    if (busy.current) return
    busy.current = true
    setAsking(null)
    setProblem(null)
    const changing = new Set([plugin.key, ...others.map((p) => p.key)])
    // Undo runs long after it was offered, so never build on the states of that moment.
    const move = (to: boolean) => (now: PluginState[]) =>
      now.map((p) => (changing.has(p.key) ? { ...p, enabled: to } : p))
    let answer: PluginState[] | null = null
    setStates(move(enabled))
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
      setProblem({ key: plugin.key, reason: reasonOf(error) })
    } finally {
      setStates(answer ?? move(!enabled))
      busy.current = false
      router.refresh()
    }
  }

  function flip(plugin: PluginState, enabled: boolean) {
    const change = { plugin, enabled, others: enabled ? missing(plugin, states) : dependents(plugin, states) }
    if (change.others.length > 0 || (!enabled && plugin.pauses)) setAsking(change)
    else void apply(change)
  }

  const allowed = canManagePlugins(role)
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-7 wide:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)] wide:gap-12">
      <section>
        <h2 className="text-base font-semibold">Plugins</h2>
        <p className="mt-1 mb-4 text-muted-foreground">
          {allowed
            ? "Switch off what you don't use and it leaves the panel. Its data is kept."
            : "Only owners and admins can change plugins."}
        </p>
        <ul className="border-t border-border">
          {states
            .filter((p) => !p.core)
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
                  <div className="text-[13px] text-muted-foreground">{p.description}</div>
                </div>
                <Switch
                  aria-label={p.label}
                  checked={p.enabled}
                  disabled={!allowed}
                  onCheckedChange={(enabled) => flip(p, enabled)}
                />
                {problem?.key === p.key && (
                  <p role="alert" className="mt-1.5 w-full text-[13px] text-status-err">
                    {p.label} wasn&apos;t changed. {problem.reason}
                  </p>
                )}
              </li>
            ))}
        </ul>
      </section>
      <PanelMap items={items} plugin={pointed} />
      {asking && (
        <ConfirmDialog open {...questionFor(asking)} onConfirm={() => void apply(asking)} onClose={() => setAsking(null)} />
      )}
    </div>
  )
}
