import Link from "next/link"

import { PluginServices } from "@/components/project/service-group"
import type { DnsKept, ProjectDns } from "@/contract/domains"
import { projectLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"

const KEPT: Record<DnsKept, string> = {
  cloudflare: "Records kept in Cloudflare",
  elsewhere: "Records kept outside the panel",
  unknown: "Nobody can tell now where its records are",
}

/** Where the DNS of the project's domains is kept, among its services. */
export function DnsServices({ project: { slug } }: ProjectScreenProps) {
  return (
    <PluginServices<ProjectDns>
      title="DNS"
      path={`/console/projects/${encodeURIComponent(slug)}/dns`}
      none={<>No domain yet. <Link href={`/new/domain?${new URLSearchParams({ project: slug })}`} className="text-link hover:underline">Add one</Link></>}
      rows={({ domains }) => domains.map(({ name, kept }) => ({
        name,
        href: `${projectLink(slug, "dns")}?${new URLSearchParams({ domain: name })}`,
        detail: KEPT[kept],
      }))}
    />
  )
}
