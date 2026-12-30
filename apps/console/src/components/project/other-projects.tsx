"use client"

import Link from "next/link"
import { useState } from "react"

import { DropdownMenuItem, DropdownMenuSeparator } from "@/components/ui/dropdown-menu"
import { JumpMenu } from "@/components/ui/jump-menu"
import type { ProjectSummary } from "@/contract/projects"
import { api } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

/** The team's other projects, at the tab that is open. They are only read when somebody opens the menu. */
export function OtherProjects({ slug, path }: { slug: string; path: string }) {
  const [found, setFound] = useState<ProjectSummary[] | "failed" | null>(null)

  async function read() {
    try {
      setFound(await api<ProjectSummary[]>("/console/projects"))
    } catch {
      setFound((known) => (Array.isArray(known) ? known : "failed"))
    }
  }

  const others = Array.isArray(found) ? found.filter((p) => p.slug !== slug) : []
  return (
    <JumpMenu
      label="Other projects"
      options={others.map((p) => ({ label: p.name, href: projectLink(p.slug, path) }))}
      note={found === null ? "Loading" : found === "failed" ? "The projects couldn't be loaded." : others.length === 0 ? "No other projects yet." : undefined}
      onOpen={() => void read()}
    >
      <DropdownMenuSeparator />
      <DropdownMenuItem asChild><Link href="/projects">All projects</Link></DropdownMenuItem>
    </JumpMenu>
  )
}
