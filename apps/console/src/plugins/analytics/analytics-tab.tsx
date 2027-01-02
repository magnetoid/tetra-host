import { Suspense } from "react"

import { LinkMenu } from "@/components/ui/link-menu"
import type { AnalyticsReport } from "@/contract/analytics"
import { api } from "@/lib/api-server"
import { getCapabilities, isLimited } from "@/lib/capabilities"
import { projectLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"
import { CloudflareNumbers } from "./cloudflare-numbers"
import { isNarrowed, reportAddress } from "./report-address"
import { askedOf, chosenFrom, ReportTools, ReportView } from "./report-view"

export async function AnalyticsTab({ project, app, searchParams }: ProjectScreenProps) {
  const { slug, mainApp } = project
  const env = project.environment.slug
  const chosen = chosenFrom(searchParams)
  const whose = { env, ...(app && { app }) }
  const query = new URLSearchParams({ ...whose, ...Object.fromEntries(askedOf(chosen)) })
  const [seen, capabilities] = await Promise.all([
    api<AnalyticsReport>(`/console/projects/${encodeURIComponent(slug)}/analytics/report?${query}`), getCapabilities(),
  ])
  const apps = project.services.filter((s) => s.kind === "app")
  const link = (name: string | null) => projectLink(slug, "analytics", { env, app: name, mainApp })

  return (
    <div className="grid gap-8">
      <div className="flex flex-wrap items-center gap-3">
        {apps.length > 1 && (
          <LinkMenu
            label="App"
            options={apps.map((a) => ({ label: a.name, href: reportAddress(link(a.name), { ...chosen, only: {} }), current: a.name === app }))}
          />
        )}
        <ReportTools report={seen} href={link(app)} chosen={chosen} canSave={!isLimited(capabilities)} />
      </div>

      {seen.note && !isNarrowed(chosen) ? (
        <p className="max-w-[560px] rounded-xl border border-dashed border-muted-foreground/40 px-6 py-8 text-muted-foreground">
          {seen.note}
        </p>
      ) : !seen.counted && !seen.note ? (
        <p className="max-w-[560px] rounded-xl border border-dashed border-muted-foreground/40 px-6 py-8 text-muted-foreground">
          Nothing counted yet. Requests are counted on the server, so the site needs nothing for it. An app that was
          deployed before the panel could count starts with its next deployment.
        </p>
      ) : <ReportView report={seen} href={link(app)} chosen={chosen} />}

      {seen.app && (
        <Suspense fallback={<p className="text-muted-foreground">Asking Cloudflare…</p>}>
          <CloudflareNumbers project={slug} query={new URLSearchParams({ ...whose, period: chosen.period === "12m" ? "90d" : chosen.period })} />
        </Suspense>
      )}
    </div>
  )
}
