import Link from "next/link"

import type { DomainsOverview, ProjectDns } from "@/contract/domains"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"

import type { ProjectScreenProps } from "../registry"
import { DnsPlace } from "./dns-place"
import { KeptElsewhere, ZoneRecords } from "./dns-tab"
import { BringDomainHere, LetDomainGo } from "./project-dns-moves"
import { canManage } from "./rules"

/** The DNS of a project's domains: where it is kept, and its records. */
export async function ProjectDnsTab({ project: { slug }, searchParams }: ProjectScreenProps) {
  const base = `/console/projects/${encodeURIComponent(slug)}/dns`
  const wanted = searchParams.domain
  const [dns, { person }] = await Promise.all([
    api<ProjectDns>(wanted ? `${base}?${new URLSearchParams({ domain: wanted })}` : base),
    getCapabilities(),
  ])
  const { domains, unlinked, open } = dns
  const canChange = canManage(person.role)
  const overview = open && (await api<DomainsOverview>("/domains/overview"))
  const entry = overview?.domains.find((d) => d.name === open?.name)
  return (
    <div className="grid gap-10">
      {domains.length > 1 && (
        <nav aria-label="Domains of this project" className="flex flex-wrap gap-2">
          {domains.map(({ name }) => (
            <Link
              key={name} href={`/projects/${encodeURIComponent(slug)}/dns?${new URLSearchParams({ domain: name })}`}
              aria-current={name === open?.name ? "page" : undefined}
              className="rounded-md border border-border px-3 py-1.5 wrap-anywhere aria-[current=page]:border-foreground aria-[current=page]:font-medium"
            >
              {name}
            </Link>
          ))}
        </nav>
      )}

      {open ? (
        <div className="grid gap-8">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="mr-auto text-lg font-semibold wrap-anywhere">{open.name}</h2>
            {canChange && domains.find((d) => d.name === open.name)?.byHand && <LetDomainGo base={base} domain={open.name} />}
          </div>
          <DnsPlace place={open} project={slug} hasMail={!!entry?.mail.length} />
          {entry?.zone
            ? <div><ZoneRecords zone={entry.zone.id} name={open.name} role={person.role} /></div>
            : open.kept === "elsewhere" && <KeptElsewhere name={open.name} needed={!!entry?.hostnames.length} />}
        </div>
      ) : (
        <section aria-labelledby="no-project-dns">
          <h2 id="no-project-dns" className="text-base font-semibold">No domain in this project yet</h2>
          <p className="mt-1.5 text-muted-foreground">
            {"A domain shows here as soon as it opens one of this project's apps. An address on a part of one, such as app.example.com, doesn't bring the whole domain. "}
            <Link href={`/projects/${encodeURIComponent(slug)}/domains`} className="text-link underline">Add one</Link>
          </p>
        </section>
      )}

      {unlinked.length > 0 && <BringDomainHere base={base} domains={unlinked} canChange={canChange} />}
    </div>
  )
}
