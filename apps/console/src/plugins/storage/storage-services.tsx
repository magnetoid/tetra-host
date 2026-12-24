import Link from "next/link"

import { PluginServices } from "@/components/project/service-group"
import type { StorageCard } from "@/contract/projects"
import { projectLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"

/** The project's buckets among its services. */
export function StorageServices({ project: { slug } }: ProjectScreenProps) {
  const tab = projectLink(slug, "storage")
  return (
    <PluginServices<StorageCard>
      title="File storage"
      path={`/console/projects/${encodeURIComponent(slug)}/cards/storage`}
      none={<>No buckets yet. <Link href={tab} className="text-link hover:underline">Open Storage</Link></>}
      rows={({ buckets }) => buckets.map((name) => ({ name, href: tab, detail: "Cloudflare R2 bucket" }))}
    />
  )
}
