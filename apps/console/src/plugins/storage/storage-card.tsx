import Link from "next/link"

import { Card } from "@/components/project/card"
import type { StorageCard as Storage } from "@/contract/projects"
import { projectLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"

export async function StorageCard({ project }: ProjectScreenProps) {
  return (
    <Card<Storage> title="File storage" project={project} segment="storage">
      {({ buckets }) => (
        <>
          {buckets.length === 0 ? (
            <p className="text-muted-foreground">No buckets yet</p>
          ) : (
            <ul className="flex flex-wrap gap-x-4">
              {buckets.map((name) => <li key={name} className="min-w-0 wrap-anywhere">{name}</li>)}
            </ul>
          )}
          <Link href={projectLink(project.slug, "storage", { env: project.environment.slug })} className="mt-2 inline-block text-link hover:underline">
            See storage
          </Link>
        </>
      )}
    </Card>
  )
}
