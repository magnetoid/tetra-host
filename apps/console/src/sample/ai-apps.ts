import type { AiAppRequest } from "@/contract/ai-app-request"
import { AI_APP_MAY, LASTS, type AiApp } from "@/contract/ai-apps"

import { ok, refuse, type Answer } from "./answer"
import type { SampleTeam } from "./team"

const DAY = 24 * 60 * 60 * 1000
const ADDRESS = "https://panel.example.com/mcp"

type Query = (name: string) => string | null
type KnownApp = { app: string; client: string; back: string }
const KNOWN: KnownApp[] = [
  { app: "Claude", client: "https://claude.ai/oauth/mcp-oauth-client-metadata", back: "https://claude.ai/api/mcp/auth_callback" },
  { app: "ChatGPT", client: "https://chatgpt.com/oauth/client.json", back: "https://chatgpt.com/connector_platform_oauth_redirect" },
  { app: "Claude Code", client: "https://claude.ai/oauth/claude-code-client-metadata", back: "http://localhost:43110/callback" },
]
/** What each of them asks with. */
export const SAMPLE_REQUESTS: Record<string, string> = Object.fromEntries(KNOWN.map(({ app, client, back }) => [app, new URLSearchParams({
  response_type: "code", client_id: client, redirect_uri: back, code_challenge: "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
  code_challenge_method: "S256", state: "sample", resource: ADDRESS, scope: "tetra:read",
}).toString()]))
// The sample connects nothing, so both answers lead to the list.
const LIST = "/account/ai-apps"
const PERSON = { id: "u-sam", email: "sam@northlight.example" }

function freeName(taken: AiApp[], wanted: string): string {
  const names = new Set(taken.map((k) => k.name.toLowerCase()))
  let name = wanted
  for (let n = 2; names.has(name.toLowerCase()); n++) name = `${wanted} ${n}`
  return name
}

function request(store: { aiApps: AiApp[]; team: SampleTeam }, query: Query): AiAppRequest | null {
  const known = KNOWN.find((k) => k.client === query("client_id") && k.back === query("redirect_uri"))
  if (!known) return null
  const host = new URL(known.client).hostname
  const to = new URL(known.back).hostname
  return {
    app: known.app, host, goesTo: to === host ? null : to, local: to === "localhost",
    person: { ...PERSON, team: store.team.name }, name: freeName(store.aiApps, known.app),
    may: AI_APP_MAY.map((m) => m.may), cancel: LIST, problem: null,
  }
}

export function sampleAiApps(now: Date): AiApp[] {
  const ago = (days: number) => new Date(now.getTime() - days * DAY).toISOString()
  return [
    { id: "ai-laptop", name: "Claude on my laptop", changes: false, prefix: "", host: "claude.ai", createdAt: ago(20), lastUsedAt: ago(0.1), expiresAt: ago(-70), expired: false },
    { id: "ai-code", name: "Claude Code", changes: true, prefix: "tetra_b80a", host: null, createdAt: ago(60), lastUsedAt: ago(9), expiresAt: ago(-30), expired: false },
  ]
}

/** `/console/ai-apps`, as the real backend answers it, and what an owner does with those of others. */
export function aiApps(
  store: { aiApps: AiApp[]; team: SampleTeam; counter: number }, method: string, parts: string[], query: Query, data: Record<string, never>, now: Date,
): Answer {
  const path = `${method} ${parts.join("/")}`
  const note = (action: string, target: string) =>
    store.team.events.unshift({ id: `e-ai-${++store.counter}`, actor: "sam@northlight.example", action, target, details: "", at: now.toISOString(), through: "" })
  if (path === "GET console/ai-apps") return ok({ address: ADDRESS, signIn: true, keys: store.aiApps })
  if (path === "GET console/ai-apps/request") {
    const asked = request(store, query)
    return asked ? ok(asked) : refuse(400, "This link doesn't say clearly which app wants to connect.")
  }
  const approved = path === "POST console/ai-apps/approve"
  if (approved || path === "POST console/ai-apps") {
    const asked = approved ? request(store, (name) => new URLSearchParams(String(data.query ?? "")).get(name)) : null
    if (approved && !asked) return refuse(400, "This link doesn't say clearly which app wants to connect.")
    if (asked && data.personId !== asked.person.id) return refuse(409, "You are signed in as somebody else now. Reload the page.")
    const name = String(data.name ?? "").split(/\s+/).filter(Boolean).join(" ")
    const days = asked ? 90 : Number(data.days)
    if (!LASTS.some((d) => d === days)) return refuse(422, "Input should be 30, 90 or 365")
    if (!name || name.length > 60) return refuse(422, "Enter a name of at most 60 characters.")
    if (store.aiApps.some((k) => k.name.toLowerCase() === name.toLowerCase())) {
      return refuse(409, `You already have an AI app called ${name}. Use another name.`)
    }
    const n = ++store.counter
    const key: AiApp = {
      id: `ai-${n}`, name, changes: asked ? String(data.may) === "change" : Boolean(data.changes), prefix: asked ? "" : `tetra_${n}`,
      host: asked?.host ?? null, createdAt: now.toISOString(),
      lastUsedAt: null, expiresAt: new Date(now.getTime() + days * DAY).toISOString(), expired: false,
    }
    store.aiApps = [key, ...store.aiApps]
    note("mcp.connect", name)
    if (asked) return ok({ address: LIST })
    return { status: 201, body: { ...key, address: ADDRESS, secret: `tetra_sample-key-${n}` } }
  }
  const key = method === "DELETE" && parts.length === 3 ? store.aiApps.find((k) => k.id === parts[2]) : undefined
  if (!key) return refuse(404, "AI app not found.")
  store.aiApps = store.aiApps.filter((k) => k !== key)
  note("mcp.disconnect", key.name)
  return ok({ ok: true })
}
