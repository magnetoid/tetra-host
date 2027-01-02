import { Suspense } from "react"

import { PageHeader } from "@/components/shell/page-header"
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
            {cards}
            <Suspense fallback={<Loading className="gap-3"><Skeleton className="h-16" /><Skeleton className="h-16" /></Loading>}>
              <PutRight />
            </Suspense>
          </>
        )}
      </div>
    </>
  )
}

/** What the Security tab of each project says, of all of them. */
async function PutRight() {
  const { team, projects } = await api<ToPutRight>("/console/security")
  return (
    <section aria-labelledby="put-right" className="min-w-0">
      <h2 id="put-right" className="text-lg font-semibold">To put right</h2>
      {team.length + projects.length === 0 ? (
        <p className="mt-1 text-muted-foreground">Nothing. All that the panel looks at is in order.</p>
      ) : (
        <div className="mt-4 grid grid-cols-[minmax(0,1fr)] items-start gap-6 xl:grid-cols-2">
          {team.length > 0 && <Checks title="In your team" checks={team} />}
          {projects.map(({ slug, name, checks }) => (
            <Checks key={slug} title={name} href={`/projects/${slug}/security`} checks={checks} />
          ))}
        </div>
      )}
    </section>
  )
}
