"use client"

import Link from "next/link"

import { DropdownMenuItem, DropdownMenuSeparator } from "@/components/ui/dropdown-menu"
import { ReadMenu } from "@/components/ui/read-menu"
import type { ProjectSummary } from "@/contract/projects"
import { api } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

/** The team's other projects, at the tab that is open. */
export function OtherProjects({ slug, path }: { slug: string; path: string }) {
  return (
    <ReadMenu
      label="Other projects" failed="The projects couldn't be loaded." none="No other projects yet."
      read={async () => (await api<ProjectSummary[]>("/console/projects"))
        .filter((p) => p.slug !== slug).map((p) => ({ label: p.name, href: projectLink(p.slug, path) }))}
    >
      <DropdownMenuSeparator />
      <DropdownMenuItem asChild><Link href="/projects">All projects</Link></DropdownMenuItem>
    </ReadMenu>
  )
}
