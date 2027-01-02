import Link from "next/link"
import type { ReactNode } from "react"

import { OriginNote } from "@/components/project/origin-note"
import { whyNot } from "@/components/project/service-state"
import { StatusDot } from "@/components/project/status-dot"
import { Card } from "@/components/ui/card"
import type { Deployment, Environment, Service } from "@/contract/projects"
import { formatDay, formatSeconds, shortCommit, versionName } from "@/lib/format"
import { appLink } from "@/lib/project-link"

/** What visitors of one app see now. `last` is its newest deployment, for when nothing is live. */
export function LiveVersion({ project, environment, service, live, last }: {
  project: string
  environment: Environment
  service: Service
  live: Deployment | null
  last?: Deployment
}) {
  const { origin, state, address } = service
  const kind = environment.kind
  const logOf = (d: Deployment) => appLink(project, service.name, "deployments", { env: environment.slug, id: d.id })
  if (!live) {
    return (
      <Card>
        <h2 className="text-base font-semibold">Nothing is live yet</h2>
        <p className="mt-1 text-muted-foreground">
          {origin === "template" ? "It comes from the marketplace and isn't installed yet." : "Deploy the app to put its first version online."}
        </p>
        {last && <p className="mt-3"><Link href={logOf(last)} className="text-link hover:underline">{origin === "template" ? "See the installation" : "See the last deployment"}</Link></p>}
      </Card>
    )
  }
  const day = formatDay(live.liveAt ?? live.createdAt)
  const wrong = whyNot(service)
  return (
    <Card>
      <h2 className="mb-3.5 flex items-center gap-2 text-base font-semibold">
        {/* This is about the version that is live, so a newer one that failed doesn't count. */}
        <StatusDot tone={state === "running" ? "ok" : wrong ? "error" : "off"} />
        {wrong
          ? wrong.what
          : state !== "running"
            ? state === "stopped" ? "Stopped" : "Can't be checked now"
            : kind === "production" ? "Live" : `${kind === "preview" ? "Preview" : environment.name} is ready`}
      </h2>
      <dl className="grid grid-cols-[88px_minmax(0,1fr)] gap-x-4 gap-y-2 wide:grid-cols-[110px_minmax(0,1fr)]">
        {address && (
          <Fact name="Address">
            <a href={`https://${address}`} target="_blank" rel="noreferrer" className="text-link hover:underline">
              {address}
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
          </Fact>
        )}
        <Fact name="Version">{versionName(live)}</Fact>
        {live.commit && (
          <Fact name="From">
            {live.branch} branch, commit {shortCommit(live.commit)}
          </Fact>
        )}
        <Fact name="Deployed">
          {`${day}${live.author ? ` by ${live.author}` : ""}${live.seconds === null ? "" : `, in ${formatSeconds(live.seconds)}`}`}
        </Fact>
      </dl>
      <div className="mt-4">
        {origin === "git" ? (
          <Link
            href={logOf(live)}
            className="text-link hover:underline"
          >
            See the build log
          </Link>
        ) : (
          <>
            <OriginNote origin={origin} />
            {origin === "template" && (
              <p className="mt-3"><Link href={logOf(live)} className="text-link hover:underline">See the installation log</Link></p>
            )}
          </>
        )}
      </div>
    </Card>
  )
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="wrap-anywhere">{children}</dd>
    </>
  )
}

