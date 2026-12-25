import { Globe } from "lucide-react"
import Link from "next/link"

import type { DnsKept, ProjectDns } from "@/contract/domains"
import { projectLink } from "@/lib/project-link"

import type { ServiceSource } from "../registry"

const KEPT: Record<DnsKept, string> = {
  cloudflare: "Records kept in Cloudflare",
  elsewhere: "Records kept outside the panel",
  unknown: "Nobody can tell now where its records are",
}

/** Where the DNS of the project's domains is kept, among its services. It is about domains, so the map has no cards of it. */
export const dnsServices: ServiceSource<ProjectDns> = {
  icon: Globe,
  onMap: false,
  path: ({ slug }) => `/console/projects/${encodeURIComponent(slug)}/dns`,
  none: ({ slug }) => (
    <>No domain yet. <Link href={`/new/domain?${new URLSearchParams({ project: slug })}`} className="text-link hover:underline">Add one</Link></>
  ),
  rows: ({ domains }, { slug }) => domains.map(({ name, kept }) => ({
    name,
    href: `${projectLink(slug, "dns")}?${new URLSearchParams({ domain: name })}`,
    detail: KEPT[kept],
  })),
}
