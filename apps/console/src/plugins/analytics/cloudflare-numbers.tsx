import { unstable_rethrow } from "next/navigation"

import type { AtCloudflare } from "@/contract/analytics"
import { api } from "@/lib/api-server"
import { formatDay } from "@/lib/format"

import { Sparkline } from "@/components/ui/sparkline"
import { number, Totals } from "@/components/ui/totals"

/** What Cloudflare counted for the app's domains. Nothing when none of them is there. */
export async function CloudflareNumbers({ project, query }: { project: string; query: URLSearchParams }) {
  const { note, domains } = await ask(project, query)
  if (!note && domains.length === 0) return null
  return (
    <section aria-labelledby="at-cloudflare" className="border-t border-border pt-7">
      <h3 id="at-cloudflare" className="text-base font-semibold">At Cloudflare</h3>
      <p className="mt-1 max-w-[640px] text-muted-foreground">
        {note || "Cloudflare answers some requests from its own copies, so those never reach the server. It counts the whole domain, with every app on it."}
      </p>
      {domains.map((d) => (
        <div key={d.domain} className="mt-6">
          <div className="mb-3 flex items-end gap-4">
            <h4 className="mr-auto min-w-0 truncate font-semibold">
              {d.domain} <span className="font-normal text-muted-foreground">since {formatDay(d.since)}</span>
            </h4>
            <Sparkline label={`Requests to ${d.domain} per day`} values={d.days.map((p) => p.requests)} className="h-9 w-28 shrink-0 sm:w-44" />
          </div>
          <Totals label={`${d.domain} at Cloudflare`} values={[
            ["Requests", number.format(d.requests)],
            ["Answered by Cloudflare", `${d.requests ? Math.round((d.cached / d.requests) * 100) : 0}%`],
            ["Visitors a day", number.format(d.visitorsADay)],
            ["Threats", number.format(d.threats)],
          ]} />
        </div>
      ))}
    </section>
  )
}

/** The page's own numbers stay when these can't be read. */
async function ask(project: string, query: URLSearchParams): Promise<AtCloudflare> {
  try {
    return await api<AtCloudflare>(`/console/projects/${encodeURIComponent(project)}/analytics/cloudflare?${query}`)
  } catch (error) {
    unstable_rethrow(error)
    console.error(error)
    return { note: "Cloudflare's numbers couldn't be read.", domains: [] }
  }
}
