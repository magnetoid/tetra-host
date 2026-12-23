import { LASTS, type AiApp } from "@/contract/ai-apps"

import { ok, refuse, type Answer } from "./answer"
import type { SampleTeam } from "./team"

const DAY = 24 * 60 * 60 * 1000
const ADDRESS = "https://panel.example.com/mcp"

export function sampleAiApps(now: Date): AiApp[] {
  const ago = (days: number) => new Date(now.getTime() - days * DAY).toISOString()
  return [
    { id: "ai-laptop", name: "Claude on my laptop", changes: false, prefix: "tetra_7c1e", createdAt: ago(20), lastUsedAt: ago(0.1), expiresAt: ago(-70), expired: false },
    { id: "ai-code", name: "Claude Code", changes: true, prefix: "tetra_b80a", createdAt: ago(60), lastUsedAt: ago(9), expiresAt: ago(-30), expired: false },
  ]
}

/** `/console/ai-apps`, as the real backend answers it, and what an owner does with those of others. */
export function aiApps(
  store: { aiApps: AiApp[]; team: SampleTeam; counter: number }, method: string, parts: string[], data: Record<string, never>, now: Date,
): Answer {
  const path = `${method} ${parts.join("/")}`
  const note = (action: string, target: string) =>
    store.team.events.unshift({ id: `e-ai-${++store.counter}`, actor: "sam@northlight.example", action, target, details: "", at: now.toISOString(), through: "" })
  if (path === "GET console/ai-apps") return ok({ address: ADDRESS, keys: store.aiApps })
  if (path === "POST console/ai-apps") {
    const name = String(data.name ?? "").split(/\s+/).filter(Boolean).join(" ")
    const days = Number(data.days)
    if (!LASTS.some((d) => d === days)) return refuse(422, "Input should be 30, 90 or 365")
    if (!name || name.length > 60) return refuse(422, "Enter a name of at most 60 characters.")
    if (store.aiApps.some((k) => k.name.toLowerCase() === name.toLowerCase())) {
      return refuse(409, `You already have an AI app called ${name}. Use another name.`)
    }
    const n = ++store.counter
    const key: AiApp = {
      id: `ai-${n}`, name, changes: Boolean(data.changes), prefix: `tetra_${n}`, createdAt: now.toISOString(),
      lastUsedAt: null, expiresAt: new Date(now.getTime() + days * DAY).toISOString(), expired: false,
    }
    store.aiApps = [key, ...store.aiApps]
    note("mcp.connect", name)
    return { status: 201, body: { ...key, address: ADDRESS, secret: `tetra_sample-key-${n}` } }
  }
  const key = method === "DELETE" && parts.length === 3 ? store.aiApps.find((k) => k.id === parts[2]) : undefined
  if (!key) return refuse(404, "AI app not found.")
  store.aiApps = store.aiApps.filter((k) => k !== key)
  note("mcp.disconnect", key.name)
  return ok({ ok: true })
}
