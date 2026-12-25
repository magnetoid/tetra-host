"use client"

import Link from "next/link"

import { Button } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { segmentOf, type Item } from "@/contract/plugins"

/** Everything a person can add. Inside a project only its services, which go into that project. */
export function NewMenu({ items, project, env }: { items: Item[]; project?: string; env?: string }) {
  const offered = project ? items.filter((item) => item.in_project) : items
  if (offered.length === 0) return null
  const query = new URLSearchParams({ ...(project && { project }), ...(env && env !== "production" && { env }) }).toString()
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="primary">{project ? "+ New service" : "+ New"}</Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {offered.map((item) => (
          <DropdownMenuItem key={item.id} asChild>
            <Link href={`/new/${segmentOf(item)}${query && `?${query}`}`}>
              {project ? item.in_project : item.label}
              <span className="block text-[13px] text-muted-foreground">{item.description}</span>
            </Link>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
