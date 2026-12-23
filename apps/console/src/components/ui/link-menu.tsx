"use client"

import Link from "next/link"

import { Button } from "./button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "./dropdown-menu"

type Option = { label: string; href: string; current: boolean }

/** A choice whose options are addresses, such as the environment of a project. */
export function LinkMenu({ label, options, none = "" }: { label: string; options: Option[]; /** Said while nothing is chosen. */ none?: string }) {
  const current = options.find((o) => o.current)?.label ?? none
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button aria-label={`${label}: ${current}`} className="max-w-56 min-w-0 shrink">
          <span className="truncate">{current}</span>
          <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true" className="size-3 shrink-0">
            <path d="m3 4.5 3 3 3-3" />
          </svg>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-56">
        {options.map((o) => (
          <DropdownMenuItem key={o.href} asChild className="truncate aria-[current]:font-semibold">
            <Link href={o.href} aria-current={o.current || undefined}>
              {o.label}
            </Link>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
