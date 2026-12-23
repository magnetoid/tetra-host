"use client"

import { useLinkStatus } from "next/link"
import type { ReactNode } from "react"

/** Inside a link of a menu: its words pulse while the page they lead to is on its way. */
export function LinkLabel({ children }: { children: ReactNode }) {
  const { pending } = useLinkStatus()
  return <span data-pending={pending || undefined} className="link-label">{children}</span>
}
