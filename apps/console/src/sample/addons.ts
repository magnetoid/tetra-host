import type { AddonService, AddonZone, ZonePlan } from "@/contract/addons"

import { ok, refuse, type Answer } from "./answer"

/** A zone's plan and the services turned on, by zone id. A zone that isn't here is on the free plan. */
export type SampleAddons = Record<string, Omit<AddonZone, "id" | "name">>

export const sampleAddons = (): SampleAddons => ({
  "z-harborcafe": { plan: "Pro", price: 20, currency: "USD", frequency: "monthly", services: ["argo"] },
})

/** The backend's catalog, in app/modules/reseller/service.py. */
const CATALOG: AddonService[] = [
  { key: "plan_pro", name: "Pro Plan", category: "plan", activation: "plan", rate_plan: "pro", description: "WAF, image optimization, and enhanced performance." },
  { key: "plan_business", name: "Business Plan", category: "plan", activation: "plan", rate_plan: "business", description: "Advanced WAF, 100% uptime SLA, custom SSL." },
  { key: "plan_enterprise", name: "Enterprise Plan", category: "plan", activation: "plan", rate_plan: "enterprise", description: "Enterprise support and advanced controls." },
  { key: "waf_managed", name: "WAF Managed Rules", category: "security", activation: "plan", rate_plan: "pro", description: "Cloudflare-managed WAF rulesets (Pro plan or above)." },
  { key: "rate_limiting", name: "Advanced Rate Limiting", category: "security", activation: "plan", rate_plan: "business", description: "Granular rate limiting (Business plan or above)." },
  { key: "argo", name: "Argo Smart Routing", category: "performance", activation: "toggle", rate_plan: "", description: "Route traffic over Cloudflare's fastest paths." },
  { key: "load_balancing", name: "Load Balancing", category: "performance", activation: "addon", rate_plan: "", description: "Traffic steering + health-checked failover (add-on subscription)." },
  { key: "workers", name: "Workers", category: "developer", activation: "addon", rate_plan: "", description: "Serverless functions at the edge (account add-on)." },
  { key: "r2", name: "R2 Storage", category: "developer", activation: "addon", rate_plan: "", description: "S3-compatible object storage (account add-on)." },
]

const PLANS = [
  { id: "free", name: "Free", price: 0 },
  { id: "pro", name: "Pro", price: 20 },
  { id: "business", name: "Business", price: 200 },
  { id: "enterprise", name: "Enterprise", price: 0 },
]

/** `cloudflare/…`, as much of it as the console reads. */
export function cloudflare(
  store: { addons: SampleAddons; zones: { id: string; name: string }[] },
  method: string,
  parts: string[],
  data: Record<string, unknown>,
): Answer {
  const [, zones, zoneId, what, key, action] = parts
  if (method === "GET" && zones === "services") return ok(CATALOG)
  if (zones !== "zones") return refuse(404, "Not found.")
  if (method === "GET" && !zoneId) {
    return ok({
      configured: true,
      can_buy: true,
      zones: store.zones.map(({ id, name }) => ({
        id, name, ...(store.addons[id] ?? { plan: "", price: 0, currency: "", frequency: "", services: [] }),
      })),
    })
  }
  const zone = store.zones.find((z) => z.id === zoneId)
  if (!zone) return refuse(404, "Zone not found.")
  const now = store.addons[zone.id] ?? { plan: "", price: 0, currency: "", frequency: "", services: [] }
  if (method === "GET" && what === "plans") {
    return ok(PLANS.map((p): ZonePlan => ({
      id: p.id, name: p.name, price: p.price, currency: "USD", frequency: "monthly",
      can_subscribe: p.id !== "enterprise", is_subscribed: p.name === (now.plan || "Free"),
    })))
  }
  if (method === "POST" && what === "subscription") {
    const plan = PLANS.find((p) => p.id === data.rate_plan_id)
    if (!plan || plan.id === "enterprise") return refuse(400, "This plan can't be bought here. Ask the platform's team.")
    store.addons[zone.id] = { ...now, plan: plan.name === "Free" ? "" : plan.name, price: plan.price, currency: "USD", frequency: "monthly" }
    return ok({ id: "sub-1", state: "Paid", price: plan.price, currency: "USD", frequency: "monthly", rate_plan_id: plan.id })
  }
  if (method === "POST" && what === "services" && action === "activate") {
    const service = CATALOG.find((s) => s.key === key)
    if (!service) return refuse(404, `Unknown service '${key}'.`)
    store.addons[zone.id] = { ...now, services: [...new Set([...now.services, service.key])].sort() }
    const note = service.activation === "toggle"
      ? `${service.name} enabled.`
      : `${service.name} requested — account-level provisioning, recorded as pending.`
    return ok({ service: service.key, note, state: "" })
  }
  return refuse(404, "Not found.")
}
