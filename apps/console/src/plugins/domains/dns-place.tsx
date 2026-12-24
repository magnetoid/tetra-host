import Link from "next/link"

import { Badge } from "@/components/ui/badge"
import { Card } from "@/components/ui/card"
import { CopyButton } from "@/components/ui/copy-button"
import type { ProjectDns } from "@/contract/domains"

type Place = NonNullable<ProjectDns["open"]>

/** Where a domain's DNS is kept, what has to be set up there, and what the internet has now. */
export function DnsPlace({ place, project, hasMail }: { place: Place; project: string; hasMail: boolean }) {
  const { name, kept, active, nameServers, nameServersNow } = place
  return (
    <Card aria-labelledby="dns-place" className="max-w-[760px]">
      <div className="flex flex-wrap items-center gap-2.5">
        <h3 id="dns-place" className="text-base font-semibold">
          {{ cloudflare: "Kept at Cloudflare, managed here", elsewhere: "Kept elsewhere", unknown: "Can't tell where it is kept" }[kept]}
        </h3>
        {kept === "cloudflare" && <Badge tone={active ? "ok" : "warn"}>{active ? "Active" : "Waiting for its name servers"}</Badge>}
      </div>
      {kept === "cloudflare" && !active && (
        <p className="mt-1.5 text-muted-foreground">
          Set these name servers where the domain was bought. Its records count from then on.
        </p>
      )}
      {kept === "unknown" && (
        <p className="mt-1.5 text-muted-foreground">
          Cloudflare doesn't answer right now. Nothing about this domain has changed.
        </p>
      )}
      <dl className="mt-4 grid gap-3">
        {kept === "cloudflare" && !active && nameServers.length > 0 && (
          <Servers label="Name servers to set" of={name} servers={nameServers} copy />
        )}
        <Servers label="Name servers now" of={name} servers={nameServersNow} />
      </dl>
      {(kept === "cloudflare" || (hasMail && kept === "elsewhere")) && (
        <p className="mt-4 flex flex-wrap gap-x-5 gap-y-1">
          {kept === "cloudflare" && (
            <Link href={`/domains/${encodeURIComponent(name)}/web`} className="text-link hover:underline">
              Encryption, HTTPS and DNSSEC
            </Link>
          )}
          {hasMail && kept === "elsewhere" && (
            <Link href={`/projects/${encodeURIComponent(project)}/mail`} className="text-link hover:underline">
              Records its mail needs
            </Link>
          )}
        </p>
      )}
    </Card>
  )
}

/** Null: DNS didn't answer. */
function Servers({ label, of, servers, copy = false }: { label: string; of: string; servers: string[] | null; copy?: boolean }) {
  return (
    <div>
      <dt className="text-[13px] text-muted-foreground">{label}</dt>
      {servers === null ? <dd>{"DNS doesn't answer"}</dd> : servers.length === 0 ? <dd>None</dd> : servers.map((server) => (
        <dd key={server} className="flex items-center gap-2 font-mono text-[13px] wrap-anywhere">
          {server}
          {copy && <CopyButton text={server} what={`name server ${server} of ${of}`} />}
        </dd>
      ))}
    </div>
  )
}
