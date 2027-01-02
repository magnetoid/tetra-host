import { CircleHelp, ShieldAlert, ShieldCheck } from "lucide-react"
import Link from "next/link"

import { Card } from "@/components/ui/card"
import type { Security, SecurityCheck } from "@/contract/security"
import { api } from "@/lib/api-server"
import { cn } from "@/lib/cn"

import type { ProjectScreenProps } from "../registry"

const ICONS = {
  fix: { icon: ShieldAlert, tone: "text-status-err" },
  unknown: { icon: CircleHelp, tone: "text-status-warn" },
  ok: { icon: ShieldCheck, tone: "text-status-ok" },
}

export async function SecurityTab({ project, securityCards }: ProjectScreenProps) {
  const { checks } = await api<Security>(`/console/projects/${encodeURIComponent(project.slug)}/security`)
  const toFix = checks.filter((c) => c.state !== "ok")
  const fine = checks.filter((c) => c.state === "ok")
  return (
    <div className="grid max-w-[720px] grid-cols-[minmax(0,1fr)] gap-8">
      {toFix.length > 0 && <Checks title="Needs attention" checks={toFix} />}
      {fine.length > 0 && <Checks title="In order" checks={fine} />}
      {securityCards}
    </div>
  )
}

/** `href`: the page of what the title names. */
export function Checks({ title, href, checks }: { title: string; href?: string; checks: SecurityCheck[] }) {
  return (
    <section aria-label={title} className="min-w-0">
      <h2 className="mb-3 text-base font-semibold wrap-anywhere">{href ? <Link href={href} className="hover:underline">{title}</Link> : title}</h2>
      <Card className="py-1">
        <ul className="divide-y divide-border">
          {checks.map((check) => <Check key={check.id} check={check} />)}
        </ul>
      </Card>
    </section>
  )
}

function Check({ check: { title, text, state, found } }: { check: SecurityCheck }) {
  const { icon: Icon, tone } = ICONS[state]
  return (
    <li className="flex gap-3 py-4">
      <Icon aria-hidden="true" className={cn("mt-0.5 size-5 shrink-0", tone)} />
      <div className="min-w-0">
        <h3 className="font-medium">{title}</h3>
        <p className="mt-0.5 text-muted-foreground">{text}</p>
        {found.length > 0 && (
          <ul className="mt-2 grid gap-1">
            {found.map(({ name, detail, path }) => (
              <li key={`${name} ${detail}`} className="wrap-anywhere">
                {path ? <Link href={path} className="text-link hover:underline">{name}</Link> : name}
                {detail && <span className="text-muted-foreground"> {detail}</span>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </li>
  )
}
