import Link from "next/link"

import { PageHeader } from "@/components/shell/page-header"
import { StatusDot } from "@/components/project/status-dot"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import type { Health } from "@/contract/platform"
import { askWithoutSession } from "@/lib/api-server"
import { UnreachableError } from "@/lib/errors"
import { formatExactTime } from "@/lib/format"
import { HEALTH } from "@/lib/health-words"

// Never from the build: it is about now. The backend itself checks at most every 30 seconds.
export const dynamic = "force-dynamic"

const OVERALL: Record<string, string> = {
  operational: "Everything works", degraded: "Some parts are slow or failing", down: "The platform is down",
}

async function read(): Promise<Health | null> {
  try {
    const { status, body } = await askWithoutSession("/status")
    return status === 200 ? (body as Health | null) : null
  } catch (error) {
    if (error instanceof UnreachableError) return null
    throw error
  }
}

/** For everybody, also without an account. The reasons for a problem are only in Platform admin. */
export default async function StatusPage() {
  const health = await read()
  return (
    <main className="mx-auto max-w-[560px] px-4 pt-[12vh] pb-18">
      <PageHeader title="Status"><form action="/status"><Button type="submit">Check again</Button></form></PageHeader>
      {health ? (
        <>
          <p className="mb-5 flex items-center gap-2.5 text-base font-medium">
            <StatusDot tone={health.overall === "operational" ? "ok" : "error"} />
            {OVERALL[health.overall] ?? OVERALL.degraded}
          </p>
          <ul aria-label="Parts of the platform" className="divide-y divide-border border-y border-border">
            {health.components.map((c) => (
              <li key={c.name} className="flex items-center gap-3 py-3">
                <span className="min-w-0 flex-1">{c.name}</span>
                <Badge tone={c.status === "operational" ? "ok" : "error"}>{HEALTH[c.status] ?? c.status}</Badge>
              </li>
            ))}
          </ul>
          <p className="mt-4 text-[13px] text-muted-foreground">{`Checked ${formatExactTime(health.updated_at)}`}</p>
        </>
      ) : (
        <p role="alert">{"The platform doesn't answer right now, so its state isn't known. Sites and apps may still be up."}</p>
      )}
      <p className="mt-8"><Link href="/projects" className="text-link hover:underline">Open the panel</Link></p>
    </main>
  )
}
