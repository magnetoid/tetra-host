import { Globe } from "lucide-react"
import Link from "next/link"

import { PageHeader } from "@/components/shell/page-header"
import { Alert } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Empty } from "@/components/ui/empty"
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
        <Alert key={name} tone="warn" live="status" className="mb-4">
          {MISSING[name] ?? `${name} doesn't answer right now.`}
        </Alert>
      ))}
      {domains.length > 0 ? (
        <DomainList domains={domains} dnsKnown={!silent.includes("Cloudflare")} />
      ) : silent.length === 0 && (
        <Empty icon={Globe} title="No domains yet">
          {canManage(person.role)
            ? "Add one you own, and it opens one of your apps."
            : "An owner or admin of your team can add one."}
        </Empty>
      )}
    </>
  )
}
