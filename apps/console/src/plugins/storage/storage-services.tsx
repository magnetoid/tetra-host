import { Archive } from "lucide-react"
import Link from "next/link"

import type { StorageCard } from "@/contract/projects"
import { projectLink } from "@/lib/project-link"

import type { ServiceSource } from "../registry"

/** The project's buckets among its services. */
export const storageServices: ServiceSource<StorageCard> = {
  icon: Archive,
  onMap: true,
  path: ({ slug }) => `/console/projects/${encodeURIComponent(slug)}/cards/storage`,
  none: ({ slug }) => (
    <>No buckets yet. <Link href={projectLink(slug, "storage")} className="text-link hover:underline">Open Storage</Link></>
  ),
  rows: ({ buckets }, { slug }) =>
    buckets.map((name) => ({ name, href: projectLink(slug, "storage"), detail: "Cloudflare R2 bucket" })),
}
