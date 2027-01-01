"use client"

import * as Dialog from "@radix-ui/react-dialog"
import { X } from "lucide-react"
import { useSearchParams } from "next/navigation"
import type { ReactNode } from "react"

import { Button } from "@/components/ui/button"
import { useGoBack } from "@/components/ui/go-back"
import type { MarketplaceEntry } from "@/contract/templates"

import { AppLogo } from "./app-logo"

/** One app in a window over the list. The address says which, so it can be sent to somebody and Back closes it. */
export function AppDialog({ app, back, children }: {
  app: MarketplaceEntry
  /** The address of the list behind it. */
  back: string
  children: ReactNode
}) {
  const goBack = useGoBack()
  const open = useSearchParams().get("app") === app.id
  // Not through the router: it would read the list again, and the window would stay until that came.
  const close = () => window.history.replaceState(null, "", back)
  return (
    <Dialog.Root open={open} onOpenChange={(next) => !next && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-scrim fade-in-out" />
        <Dialog.Content
          {...goBack}
          className="pop-in-out fixed top-1/2 left-1/2 z-50 max-h-[calc(100dvh-32px)] w-[calc(100vw-32px)] max-w-[640px] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-3xl border border-border bg-popover p-5 text-popover-foreground shadow-lg outline-none wide:p-6"
        >
          <div className="mb-6 flex items-start gap-4">
            <AppLogo app={app} large />
            <div className="min-w-0 flex-1">
              <Dialog.Title className="text-lg font-semibold wrap-anywhere">{app.name}</Dialog.Title>
              <p className="text-[13px] text-muted-foreground">{app.category}</p>
              <Dialog.Description className="mt-1.5 wrap-anywhere">{app.description}</Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <Button aria-label="Close" className="-mt-1 -mr-1 size-9 border-transparent px-0"><X aria-hidden="true" /></Button>
            </Dialog.Close>
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
