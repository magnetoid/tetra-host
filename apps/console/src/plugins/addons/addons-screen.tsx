import type { AddonService, AddonZones } from "@/contract/addons"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import { Addons } from "./addons"

/** Team Settings, Add-ons: Cloudflare plans and services on the team's zones. */
export async function AddonsScreen() {
  const [zones, catalog, { person }] = await Promise.all([
    api<AddonZones>("/cloudflare/zones"),
    api<AddonService[]>("/cloudflare/services"),
    getCapabilities(),
  ])
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Add-ons</h2>
      <p className="mb-5 max-w-[560px] text-muted-foreground">
        Cloudflare plans and services for the team's domains. What they cost is billed through this platform.
      </p>
      {!zones.configured ? (
        <p className="text-muted-foreground">Cloudflare isn't set up on this platform yet.</p>
      ) : zones.zones.length === 0 ? (
        <p className="text-muted-foreground">No domains on Cloudflare yet. Add-ons go on a domain's Cloudflare zone.</p>
      ) : (
        <Addons initial={zones} catalog={catalog} canChange={person.role !== "member" && zones.can_buy} canBuy={zones.can_buy} />
      )}
    </section>
  )
}
