"use client"

import { useState, type ReactNode } from "react"

import { JumpMenu, type Jump } from "./jump-menu"

/** A `JumpMenu` whose options are only read when somebody opens it. */
export function ReadMenu({ label, read, failed, none, children }: {
  label: string
  read: () => Promise<Jump[]>
  /** Said when they couldn't be read, and when there are none. */
  failed: string
  none: string
  children?: ReactNode
}) {
  const [found, setFound] = useState<Jump[] | "failed" | null>(null)

  async function open() {
    try {
      setFound(await read())
    } catch {
      setFound((known) => (Array.isArray(known) ? known : "failed"))
    }
  }

  return (
    <JumpMenu
      label={label}
      options={Array.isArray(found) ? found : []}
      note={found === null ? "Loading" : found === "failed" ? failed : found.length === 0 ? none : undefined}
      onOpen={() => void open()}
    >
      {children}
    </JumpMenu>
  )
}
