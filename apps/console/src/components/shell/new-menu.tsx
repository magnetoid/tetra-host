"use client"

import Link from "next/link"

import { Button } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { segmentOf, type Item } from "@/contract/plugins"

const offered = (items: Item[], project?: string) => (project ? items.filter((item) => item.in_project) : items)

export const hasNewItems = (items: Item[], project?: string) => offered(items, project).length > 0

/** What the menu offers, also where it opens elsewhere. `onPick` hears of a choice before its page opens. */
export function NewMenuItems({ items, project, env, onPick }: { items: Item[]; project?: string; env?: string; onPick?: () => void }) {
  const query = new URLSearchParams({ ...(project && { project }), ...(env && env !== "production" && { env }) }).toString()
  return offered(items, project).map((item) => (
    <DropdownMenuItem key={item.id} asChild onSelect={onPick}>
      <Link href={`/new/${segmentOf(item)}${query && `?${query}`}`}>
        {project ? item.in_project : item.label}
        <span className="block text-[13px] text-muted-foreground">{item.description}</span>
      </Link>
    </DropdownMenuItem>
  ))
}

/** Everything a person can add. Inside a project only its services, which go into that project. */
export function NewMenu({ items, project, env }: { items: Item[]; project?: string; env?: string }) {
  if (!hasNewItems(items, project)) return null
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="primary">{project ? "+ New service" : "+ New"}</Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <NewMenuItems items={items} project={project} env={env} />
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
