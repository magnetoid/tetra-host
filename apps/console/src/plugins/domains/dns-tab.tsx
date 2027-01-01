import { Alert } from "@/components/ui/alert"
import type { Address, DnsAnswer } from "@/contract/domains"
import type { Role } from "@/contract/plugins"
import { api } from "@/lib/api-server"

import type { DomainScreenProps } from "../registry"
import { Records } from "./records"
import { RecordsToAdd } from "./records-to-add"
import { canManage } from "./rules"

export async function DnsTab({ domain, silent, role }: DomainScreenProps) {
  const { zone, name } = domain
  if (!zone) {
    return silent.includes("Cloudflare")
      ? <p>Cloudflare doesn't answer right now, so the DNS records can't be shown. Nothing about them has changed.</p>
      : <KeptElsewhere name={name} needed={domain.hostnames.length > 0} />
  }
  return (
    <>
      {zone.status !== "active" && (
        <Alert tone="warn" live="status" className="mb-6 max-w-[760px]">
          These records don't count yet. Set the name servers that Cloudflare gave you for {name} where you bought it.
        </Alert>
      )}
      <ZoneRecords zone={zone.id} name={name} role={role} />
    </>
  )
}

export async function ZoneRecords({ zone, name, role }: { zone: string; name: string; role: Role }) {
  const answer = await api<DnsAnswer>(`/dns?${new URLSearchParams({ zone })}`)
  return (
    <Records
      key={zone} zone={zone} domain={name} canChange={canManage(role)}
      initial={answer.providers.some((p) => p.status === "degraded") ? null : answer.records}
    />
  )
}

export async function KeptElsewhere({ name, needed }: { name: string; needed: boolean }) {
  const addresses = needed ? await api<Address[]>(`/domains?${new URLSearchParams({ under: name })}`) : []
  return (
    <section className="max-w-[760px]">
      <h2 className="text-base font-semibold">The DNS of this domain is kept elsewhere.</h2>
      <p className="mt-1.5 text-muted-foreground">
        {addresses.length > 0 ? "Change it there. These are the records its addresses need." : "Change its records there."}
      </p>
      {addresses.map((address) => (
        <section key={address.id} aria-label={address.hostname} className="mt-6">
          <h3 className="mb-2.5 font-medium wrap-anywhere">{address.hostname}</h3>
          <RecordsToAdd address={address} />
        </section>
      ))}
    </section>
  )
}
