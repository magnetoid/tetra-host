"use client"

import Link from "next/link"
import type { ReactNode } from "react"

import { Tooltip } from "@/components/ui/tooltip"

import { LinkLabel } from "./link-label"

/** One line of the menu on the left. While that is narrow, a wide screen shows its icon and names it in a tooltip. */
export function MenuLink({ href, label, icon, current, narrow }: {
  href: string; label: string; icon?: ReactNode; current: boolean; narrow: boolean
}) {
  const link = (
    <Link
      href={href}
      aria-current={current ? "page" : undefined}
      className="flex items-center gap-2.5 rounded-md px-2 py-[7px] whitespace-nowrap hover:bg-accent aria-[current]:bg-selected aria-[current]:font-medium wide:px-2.5 [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-muted-foreground aria-[current]:[&_svg]:text-foreground"
    >
      {/* A phone's bar has no room for icons beside all five words. */}
      {icon && <span className="hidden h-5 items-center wide:flex">{icon}</span>}
      <span className={narrow && icon ? "wide:sr-only" : undefined}><LinkLabel>{label}</LinkLabel></span>
    </Link>
  )
  return narrow ? <Tooltip label={label} side="right">{link}</Tooltip> : link
}
