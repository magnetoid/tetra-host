"use client"

import { PanelLeft } from "lucide-react"
import { useCallback, useEffect, useState, type ReactNode } from "react"

import { Tooltip, TooltipProvider } from "@/components/ui/tooltip"
import type { Capabilities } from "@/contract/plugins"
import { rememberMenu } from "@/lib/menu-width"

import { AccountMenu } from "./account-menu"
import { Rail } from "./rail"

/** The menu on the left, the row on top with the path and the account, and the page. */
export function ShellFrame({ capabilities, icons, narrow: before, path, children }: {
  capabilities: Capabilities
  /** By item id. Made on the server, where the plugins are. */
  icons: Record<string, ReactNode>
  /** How the person left the menu. Read on the server, so nothing jumps when the page opens. */
  narrow: boolean
  /** Where the open page is. */
  path?: ReactNode
  children: ReactNode
}) {
  const [narrow, setNarrow] = useState(before)
  const toggle = useCallback(() => {
    rememberMenu(!narrow)
    setNarrow(!narrow)
  }, [narrow])
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "b" || !(event.metaKey || event.ctrlKey) || event.shiftKey || event.altKey) return
      event.preventDefault()
      toggle()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [toggle])
  const label = narrow ? "Widen the menu" : "Narrow the menu"
  return (
    <TooltipProvider delayDuration={300}>
      <div className="min-h-screen wide:grid wide:grid-cols-[auto_minmax(0,1fr)]">
        <a
          href="#content"
          className="sr-only z-50 rounded-md bg-background px-3 py-2 focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
        >
          Skip to content
        </a>
        <Rail capabilities={capabilities} icons={icons} narrow={narrow} />
        <div className="min-w-0">
          {/* On a phone the menu is a bar on top, which has the account already, so only the path is left. */}
          <div className="flex items-center gap-2 px-2.5 wide:px-4 wide:pt-3">
            <Tooltip label={label} side="bottom" align="start">
              <button
                type="button" aria-label={label} aria-expanded={!narrow} aria-keyshortcuts="Meta+B Control+B" onClick={toggle}
                className="hidden size-9 shrink-0 cursor-pointer place-items-center wide:grid rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
              >
                <PanelLeft aria-hidden="true" className="size-4" />
              </button>
            </Tooltip>
            <div className="min-w-0 flex-1">{path}</div>
            <div className="hidden shrink-0 wide:block"><AccountMenu person={capabilities.person} team={capabilities.team} /></div>
          </div>
          <main id="content" tabIndex={-1} className="outline-none">{children}</main>
        </div>
      </div>
    </TooltipProvider>
  )
}
