"use client"

import Link from "next/link"
import type { ReactNode } from "react"

import { Button } from "./button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "./dropdown-menu"

export type Jump = { label: string; href: string }

/** Beside a name in the path on top of a page: leads to others of the same kind. */
export function JumpMenu({ label, options, note, onOpen, children }: {
  label: string
  options: Jump[]
  /** Said instead of options, such as while they are read. */
  note?: string
  onOpen?: () => void
  /** Items that are always there, below the options. */
  children?: ReactNode
}) {
  return (
    <DropdownMenu onOpenChange={(open) => { if (open) onOpen?.() }}>
      <DropdownMenuTrigger asChild>
        <Button aria-label={label} className="-ml-1 h-7 w-6 shrink-0 border-transparent px-0 text-muted-foreground">
          <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true" className="size-3.5 shrink-0">
            <path d="m3 4.5 3 3 3-3" />
          </svg>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        {/* An item, because a menu may hold nothing else that is read out. */}
        {note && <DropdownMenuItem disabled>{note}</DropdownMenuItem>}
        {options.map((o) => (
          <DropdownMenuItem key={o.href} asChild className="truncate"><Link href={o.href}>{o.label}</Link></DropdownMenuItem>
        ))}
        {children}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
