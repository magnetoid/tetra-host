"use client"

import Link from "next/link"
import { useId, useState, type ReactNode } from "react"

import { PageHeader } from "@/components/shell/page-header"
import type { Environment } from "@/contract/projects"
import type { MarketplaceApp, MarketplaceKind } from "@/contract/templates"
import { formatSize } from "@/lib/format"

import { AppLogo } from "./app-logo"
import { InstallForm } from "./install-form"

/** What an app is made of, before anybody installs it. */
export function AppPage({ app, places, env, back, mayInstall }: {
  app: MarketplaceApp
  places: { projects: { slug: string; name: string }[]; project?: string; environments?: Environment[] }
  env?: string
  back: string
  mayInstall: boolean
}) {
  const [slug, setSlug] = useState(app.kinds[0].slug)
  const kind = app.kinds.find((k) => k.slug === slug) ?? app.kinds[0]
  return (
    <>
      <p className="mb-3"><Link href={back} className="text-link hover:underline">Marketplace</Link></p>
      <PageHeader title={app.name}><span className="text-muted-foreground">{app.category}</span></PageHeader>
      <div className="grid max-w-[720px] grid-cols-[minmax(0,1fr)] gap-7">
        <div className="flex items-start gap-4">
          <AppLogo app={app} large />
          <div className="grid min-w-0 gap-1.5">
            <p className="wrap-anywhere">{app.description}</p>
            {app.documentation && (
              <p><a href={app.documentation} target="_blank" rel="noreferrer" className="text-link hover:underline">Documentation</a></p>
            )}
          </div>
        </div>
        {app.kinds.length > 1 && <Kinds kinds={app.kinds} chosen={slug} onChoose={setSlug} />}
        <dl className="grid gap-x-6 gap-y-2.5 wide:grid-cols-[120px_minmax(0,1fr)]">
          <Fact name="Parts">{kind.parts.map(partText).join(", ")}</Fact>
          <Fact name="Memory">{`Up to ${formatSize(kind.memory_mb * 1024 ** 2)}${kind.parts.length > 1 ? " for all parts" : ""}`}</Fact>
          <Fact name="Opens">{portsText(kind.ports)}</Fact>
          <Fact name="Comes from">{app.source}</Fact>
        </dl>
        {mayInstall
          ? <InstallForm slug={slug} startName={app.id} {...places} env={env} />
          : <p className="text-muted-foreground">Ask an owner or admin of your team to install it.</p>}
      </div>
    </>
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
  const id = useId()
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-1.5 font-medium">Choose how to install it</legend>
      {kinds.map((kind) => (
        <label key={kind.slug} className="flex items-center gap-2">
          <input type="radio" name={id} checked={kind.slug === chosen} onChange={() => onChoose(kind.slug)} />
          {`${kind.label}${kind.recommended ? ", recommended" : ""}`}
        </label>
      ))}
    </fieldset>
  )
}
