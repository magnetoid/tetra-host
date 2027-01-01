"use client"

import { X } from "lucide-react"
import { useSearchParams } from "next/navigation"
import type { ReactNode } from "react"

import { Button } from "@/components/ui/button"
import { DialogClose, DialogText, DialogTitle, DialogWindow } from "@/components/ui/dialog"
import type { MarketplaceEntry } from "@/contract/templates"

import { AppLogo } from "./app-logo"

/** One app in a window over the list. The address says which, so it can be sent to somebody and Back closes it. */
export function AppDialog({ app, back, children }: {
  app: MarketplaceEntry
  /** The address of the list behind it. */
  back: string
  children: ReactNode
}) {
  const open = useSearchParams().get("app") === app.id
  // Not through the router: it would read the list again, and the window would stay until that came.
  const close = () => window.history.replaceState(null, "", back)
  return (
    <DialogWindow open={open} size="wide" onClose={close} className="wide:p-6">
      <div className="mb-6 flex items-start gap-4">
        <AppLogo app={app} large />
        <div className="min-w-0 flex-1">
          <DialogTitle className="text-lg font-semibold wrap-anywhere">{app.name}</DialogTitle>
          <p className="text-[13px] text-muted-foreground">{app.category}</p>
          <DialogText className="mt-1.5 wrap-anywhere">{app.description}</DialogText>
        </div>
        <DialogClose asChild>
          <Button aria-label="Close" className="-mt-1 -mr-1 size-9 border-transparent px-0"><X aria-hidden="true" /></Button>
        </DialogClose>
      </div>
      {children}
    </DialogWindow>
  )
}
