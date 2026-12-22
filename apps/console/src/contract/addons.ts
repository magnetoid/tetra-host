/** `GET /cloudflare/zones`: the team's zones. `plan` is empty for the free plan. */
export type AddonZone = {
  id: string
  name: string
  plan: string
  price: number
  currency: string
  frequency: string
  /** Keys of the services turned on, from the catalog. */
  services: string[]
}
/** `can_buy`: plans and paid services can be turned on from the panel. */
export type AddonZones = { configured: boolean; can_buy: boolean; zones: AddonZone[] }

/** `GET /cloudflare/services`. A `plan` service comes with a plan; `addon` is set up by the platform's team. */
export type AddonService = {
  key: string
  name: string
  category: string
  activation: "plan" | "toggle" | "addon"
  rate_plan: string
  description: string
}

/** `GET /cloudflare/zones/{id}/plans`. */
export type ZonePlan = {
  id: string
  name: string
  price: number
  currency: string
  frequency: string
  can_subscribe: boolean
  is_subscribed: boolean
}

export type ServiceTurnedOn = { service: string; note: string; state: string }
