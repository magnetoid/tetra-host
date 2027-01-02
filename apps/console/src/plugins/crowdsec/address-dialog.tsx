"use client"

import { useSearchParams } from "next/navigation"
import type { ReactNode } from "react"

import { Button } from "@/components/ui/button"
import { Dialog } from "@/components/ui/dialog"

/** One address in a window over the list. Back closes it too. */
export function AddressDialog({ address, back, children }: {
  address: string
  /** The address of the list behind it. */
  back: string
  children: ReactNode
}) {
  const open = useSearchParams().get("from") === address
  // Not through the router: it would read the list again, and the window would stay until that came.
  const close = () => window.history.replaceState(null, "", back)
  return (
    <Dialog open={open} size="wide" onClose={close} title={address} footer={<Button onClick={close}>Close</Button>}>
      <div className="mt-3">{children}</div>
    </Dialog>
  )
}
