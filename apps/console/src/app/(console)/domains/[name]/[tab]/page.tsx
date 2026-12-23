import Link from "next/link"

import type { Search } from "@/components/project/project-frame"
import { NotAvailable, SwitchedOff } from "@/components/shell/not-available"
import { Page } from "@/components/shell/page-header"
import { Tabs } from "@/components/shell/tabs"
import type { DomainsOverview } from "@/contract/domains"
import { segmentOf } from "@/contract/plugins"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"

type Props = { params: Promise<{ name: string; tab: string }>; searchParams: Promise<Search> }

const BACK = { href: "/domains", label: "Go to Domains" }

/** One domain. Its tabs come from plugins, like those of a project. */
export default async function DomainPage({ params, searchParams }: Props) {
  const [{ name: part, tab }, search, capabilities] = await Promise.all([params, searchParams, getCapabilities()])
  const { items, person } = capabilities
  if (items.domain_tabs.length === 0) return <Page><SwitchedOff role={person.role} /></Page>

  const name = decodeURIComponent(part).toLowerCase()
  const { domains, providers } = await api<DomainsOverview>("/domains/overview")
  const domain = domains.find((d) => d.name === name)
  const silent = providers.filter((p) => p.status === "degraded").map((p) => p.name)
  if (!domain) {
    return (
      <Page>
        <NotAvailable
          what={silent.length ? `This domain can't be shown now, because ${silent.join(" and ")} doesn't answer.` : "Domain not found."}
          back={BACK}
        />
      </Page>
    )
  }
  const current = items.domain_tabs.find((item) => segmentOf(item) === tab)
  return (
    <>
      <header className="border-b border-border px-4 pt-4 wide:px-8 wide:pt-2">
        <title>{`${name}, ${current?.label ?? "Not available"} | Tetra`}</title>
        <div className="mx-auto max-w-[1016px]">
          <Link href={BACK.href} className="text-[13px] text-link hover:underline">All domains</Link>
          <h1 className="mt-0.5 mb-3.5 truncate text-2xl leading-tight font-semibold tracking-[-0.015em]">{name}</h1>
          <Tabs
            label="Domain"
            tabs={items.domain_tabs.map((item) => ({
              key: item.id, label: item.label, current: item === current,
              href: `/domains/${encodeURIComponent(name)}/${segmentOf(item)}`,
            }))}
          />
        </div>
      </header>
      <Page underTabs>
        {openScreen(capabilities, "domain_tabs", tab, {
          domain, silent, role: person.role,
          searchParams: Object.fromEntries(Object.entries(search).map(([key, value]) => [key, Array.isArray(value) ? value[0] : value])),
        }) ?? <SwitchedOff role={person.role} />}
      </Page>
    </>
  )
}
