"use client"

import Link from "next/link"

import { DropdownMenuItem, DropdownMenuSeparator } from "@/components/ui/dropdown-menu"
import { ReadMenu } from "@/components/ui/read-menu"
import type { DomainsOverview } from "@/contract/domains"
import { api } from "@/lib/api-client"

/** The team's other domains, at the tab that is open. */
export function OtherDomains({ name, tab }: { name: string; tab?: string }) {
  return (
    <ReadMenu
      label="Other domains" failed="The domains couldn't be loaded." none="No other domains yet."
      read={async () => (await api<DomainsOverview>("/domains/overview")).domains
        .filter((d) => d.name !== name.toLowerCase())
        .map((d) => ({ label: d.name, href: `/domains/${encodeURIComponent(d.name)}${tab ? `/${tab}` : ""}` }))}
    >
      <DropdownMenuSeparator />
      <DropdownMenuItem asChild><Link href="/domains">All domains</Link></DropdownMenuItem>
    </ReadMenu>
  )
}
