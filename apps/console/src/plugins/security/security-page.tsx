import { Suspense } from "react"

import { PageHeader } from "@/components/shell/page-header"
import { Alert } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Loading, Skeleton } from "@/components/ui/skeleton"
import { TabLinks } from "@/components/ui/tab-links"
import type { ToPutRight } from "@/contract/security"
import { api } from "@/lib/api-server"

import type { MenuScreenProps } from "../registry"
import { Checks } from "./security-tab"

/** Everything about security in one place. Its tabs and cards come from other plugins. */
export async function SecurityPage({ searchParams, security }: MenuScreenProps) {
  const { tabs = [], open, cards } = security ?? {}
  return (
    <>
      <PageHeader title="Security" />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
        {tabs.length > 0 && (
          <div className="flex">
            <TabLinks label="Security" tabs={[
              { name: "Overview", href: "/security", current: !open },
              ...tabs.map(({ segment, label }) => ({
                name: label, href: `/security?show=${segment}`, current: !!open && searchParams.show === segment,
              })),
            ]} />
          </div>
        )}
        {open ?? (
          <>
            <Suspense fallback={<Loading className="gap-3"><Skeleton className="h-16" /><Skeleton className="h-16" /></Loading>}>
              <PutRight />
            </Suspense>
            {cards}
          </>
        )}
      </div>
    </>
  )
}

/** What the Security tab of each project says, of all of them. */
async function PutRight() {
  const { team, projects } = await api<ToPutRight>("/console/security")
  const count = [team, ...projects.map((p) => p.checks)].flat().length
  if (count === 0) {
    return <Alert tone="ok" title="All in order">Nothing to put right in your team or its projects.</Alert>
  }
  return (
    <section aria-labelledby="attention" className="min-w-0 pb-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h2 id="attention" className="text-lg font-semibold">Needs attention</h2>
        <Badge tone="error">{count === 1 ? "1 thing to put right" : `${count} things to put right`}</Badge>
      </div>
      <div className="mt-4 grid grid-cols-[minmax(0,1fr)] items-start gap-6 xl:grid-cols-2">
        {team.length > 0 && <Checks level={3} title="Your team" checks={team} />}
        {projects.map(({ slug, name, checks }) => (
          <Checks level={3} key={slug} title={name} href={`/projects/${slug}/security`} checks={checks} />
        ))}
      </div>
    </section>
  )
}
