import Link from "next/link"

import { PageHeader } from "@/components/shell/page-header"
import { Button } from "@/components/ui/button"
import type { DomainsOverview } from "@/contract/domains"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import { DomainList } from "./domain-list"
import { RoutingNotice } from "./routing-notice"
import { canManage } from "./rules"

const MISSING: Record<string, string> = {
  Cloudflare: "Cloudflare doesn't answer right now, so domains that only have DNS records here are missing.",
  Mailcow: "The mail server doesn't answer right now, so mailboxes aren't shown.",
}

export async function DomainsPage() {
  const [{ domains, providers }, { person }] = await Promise.all([api<DomainsOverview>("/domains/overview"), getCapabilities()])
  const silent = providers.filter((p) => p.status === "degraded").map((p) => p.name)
  return (
    <>
      <PageHeader title="Domains">
        {canManage(person.role) && (
          <Button asChild variant="primary"><Link href="/new/domain">Add a domain</Link></Button>
        )}
      </PageHeader>
      <RoutingNotice />
      {silent.map((name) => (
        <p key={name} role="status" className="mb-4 rounded-lg bg-status-warn-soft px-4 py-3 text-status-warn">
          {MISSING[name] ?? `${name} doesn't answer right now.`}
        </p>
      ))}
      {domains.length > 0 ? (
        <DomainList domains={domains} dnsKnown={!silent.includes("Cloudflare")} />
      ) : silent.length === 0 && (
        <section className="border-t border-border py-8">
          <p className="font-medium">No domains yet.</p>
          <p className="mt-1 text-muted-foreground">
            {canManage(person.role)
              ? "Add one you own, and it opens one of your apps."
              : "An owner or admin of your team can add one."}
          </p>
        </section>
      )}
    </>
  )
}
