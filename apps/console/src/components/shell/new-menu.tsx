"use client"

import Link from "next/link"

import { Button } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { segmentOf, type Item } from "@/contract/plugins"

/** Everything a person can add. Inside a project, what they add goes into that project. */
export function NewMenu({
  items,
  project,
  env,
  variant = "primary",
}: {
  items: Item[]
  project?: string
  env?: string
  variant?: "primary" | "secondary"
}) {
  const query = new URLSearchParams({ ...(project && { project }), ...(env && { env }) }).toString()
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant={variant}>+ New</Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {items.map((item) => (
          <DropdownMenuItem key={item.id} asChild>
            <Link href={`/new/${segmentOf(item)}${query && `?${query}`}`}>
              {item.label}
              <span className="block text-[13px] text-muted-foreground">{item.description}</span>
            </Link>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
