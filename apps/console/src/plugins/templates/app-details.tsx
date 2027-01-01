"use client"

import { useState, type ReactNode } from "react"

import { Radio, RadioGroup } from "@/components/ui/choice"
import type { Environment } from "@/contract/projects"
import type { MarketplaceApp, MarketplaceKind } from "@/contract/templates"
import { formatSize } from "@/lib/format"

import { InstallForm } from "./install-form"
import { InstallProgress, type Begun } from "./install-progress"

/** What an app is made of, and the form that installs it. */
export function AppDetails({ app, places, env, mayInstall }: {
  app: MarketplaceApp
  places: { projects: { slug: string; name: string }[]; project?: string; environments?: Environment[] }
  env?: string
  mayInstall: boolean
}) {
  const [slug, setSlug] = useState(app.kinds[0].slug)
  const [begun, setBegun] = useState<Begun | null>(null)
  const kind = app.kinds.find((k) => k.slug === slug) ?? app.kinds[0]
  if (begun) return <InstallProgress key={begun.answer.deployment_id} title={app.name} begun={begun} onAgain={setBegun} />
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      {app.kinds.length > 1 && <Kinds kinds={app.kinds} chosen={slug} onChoose={setSlug} />}
      <dl className="grid gap-x-6 gap-y-2.5 wide:grid-cols-[120px_minmax(0,1fr)]">
        <Fact name="Parts">{kind.parts.map(partText).join(", ")}</Fact>
        <Fact name="Memory">{`Up to ${formatSize(kind.memory_mb * 1024 ** 2)}${kind.parts.length > 1 ? " for all parts" : ""}`}</Fact>
        <Fact name="Opens">{portsText(kind.ports)}</Fact>
        <Fact name="Comes from">{app.source}</Fact>
        {app.documentation && (
          <Fact name="More">
            <a href={app.documentation} target="_blank" rel="noreferrer" className="text-link hover:underline">Documentation</a>
          </Fact>
        )}
      </dl>
      {mayInstall
        ? <InstallForm slug={slug} startName={app.id} title={app.name} {...places} env={env} onBegun={setBegun} />
        : <p className="text-muted-foreground">Ask an owner or admin of your team to install it.</p>}
    </div>
  )
}

const partText = ({ name, version }: MarketplaceKind["parts"][number]) => `${name} ${version || "(newest when installed)"}`

function portsText(ports: MarketplaceKind["ports"]): string {
  if (!ports.length) return "Nothing besides its address"
  const own = ports.filter((p) => p.server !== null).map((p) => `${p.server}${p.protocol === "udp" ? " (UDP)" : ""}`)
  const any = ports.length - own.length
  return [
    own.length && `Port${own.length > 1 ? "s" : ""} ${own.join(", ")}. Only one app on the server can have ${own.length > 1 ? "them" : "it"}.`,
    any && `${any} free port${any > 1 ? "s" : ""} of the server, chosen when it starts.`,
  ].filter(Boolean).join(" ")
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="wrap-anywhere">{children}</dd>
    </>
  )
}

function Kinds({ kinds, chosen, onChoose }: { kinds: MarketplaceKind[]; chosen: string; onChoose: (slug: string) => void }) {
  return (
    <RadioGroup legend="Choose how to install it" value={chosen} onChange={onChoose}>
      {kinds.map((kind) => (
        <Radio key={kind.slug} value={kind.slug} label={`${kind.label}${kind.recommended ? ", recommended" : ""}`} />
      ))}
    </RadioGroup>
  )
}
