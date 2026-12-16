import { unstable_rethrow } from "next/navigation"

import type { Address, ZoneSettings, ZoneTraffic } from "@/contract/domains"
import { api } from "@/lib/api-server"
import { projectLink } from "@/lib/project-link"

import type { DomainScreenProps } from "../registry"
import { DomainAddresses } from "./domain-addresses"
import { RoutingNotice } from "./routing-notice"
import { canManage } from "./rules"
import { ZoneTools } from "./zone-settings"

const number = new Intl.NumberFormat("en-GB")

export async function WebTab({ domain, role }: DomainScreenProps) {
  const { name, zone, hostnames } = domain
  const known = new Set(hostnames.map((h) => h.id))
  const [addresses, settings, traffic] = await Promise.all([
    known.size ? api<Address[]>(`/domains?${new URLSearchParams({ under: name })}`) : [],
    zone && orNull(api<ZoneSettings>(`/dns/zones/${encodeURIComponent(zone.id)}/settings`)),
    zone && orNull(api<ZoneTraffic>(`/dns/zones/${encodeURIComponent(zone.id)}/analytics?days=7`)),
  ])
  const places = Object.fromEntries(hostnames.map((h) => [
    h.id,
    h.service
      ? {
          text: `Opens ${h.service.name} in ${h.service.project_name}`,
          href: projectLink(h.service.project_slug, "domains", { env: h.service.environment_slug, app: h.service.name }),
        }
      : undefined,
  ]).filter(([, place]) => place)) as Record<string, { text: string; href: string }>
  return (
    <div className="max-w-[820px]">
      <RoutingNotice />
      <section aria-labelledby="addresses">
        <h2 id="addresses" className="mb-3.5 text-base font-semibold">Addresses</h2>
        <DomainAddresses initial={addresses.filter((a) => known.has(a.id))} places={places} canChange={canManage(role)} />
      </section>
      {zone && (
        <>
          <section aria-labelledby="traffic" className="mt-10">
            <h2 id="traffic" className="mb-2 text-base font-semibold">Last 7 days</h2>
            <Traffic traffic={traffic} />
          </section>
          <ZoneTools zone={zone.id} domain={name} settings={settings} canChange={canManage(role)} />
        </>
      )}
    </div>
  )
}

/** One part that can't be read doesn't take the page down. */
async function orNull<T>(reading: Promise<T>): Promise<T | null> {
  try {
    return await reading
  } catch (error) {
    unstable_rethrow(error)
    console.error(error)
    return null
  }
}

function Traffic({ traffic }: { traffic: ZoneTraffic | null }) {
  if (!traffic) return <p className="text-muted-foreground">Not known. Cloudflare didn't give the numbers.</p>
  const { requests, cached_requests } = traffic.totals
  if (requests === 0) return <p className="text-muted-foreground">No visits through Cloudflare.</p>
  const visitors = Math.round(traffic.points.reduce((sum, p) => sum + p.uniques, 0) / Math.max(1, traffic.points.length))
  return (
    <p>
      {number.format(requests)} requests from about {number.format(visitors)} visitors a day. Cloudflare answered{" "}
      {Math.round((cached_requests / requests) * 100)}% of them from its own copies.
    </p>
  )
}
