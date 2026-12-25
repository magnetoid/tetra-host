"use client"

import { X } from "lucide-react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { useEffect, useRef, type MouseEvent, type ReactNode } from "react"

import { Button } from "@/components/ui/button"
import { panelAddress } from "@/lib/panel-address"

/** A service's pages beside the map. `page` is where they are on their own. */
export function MapPanel({ project, title, page, address, onClose, children }: {
  project: string
  title: string
  page: string
  /** Changes with what is shown. */
  address: string
  onClose: () => void
  children: ReactNode
}) {
  const router = useRouter()
  const panel = useRef<HTMLElement>(null)
  useEffect(() => panel.current?.focus({ preventScroll: true }), [title])
  // The link that led to another page in here is gone with the last one, and the keyboard with it.
  useEffect(() => {
    if ((document.activeElement ?? document.body) === document.body) panel.current?.focus({ preventScroll: true })
  }, [address])

  // The screens in here are the same as on the service's own pages and know nothing of the map. In the capture phase,
  // since Next's links go on their own when the click bubbles.
  function follow(event: MouseEvent<HTMLDivElement>) {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    const link = (event.target as Element).closest("a")
    if (!link || !event.currentTarget.contains(link) || link.hasAttribute("download") || (link.target && link.target !== "_self")) return
    const beside = panelAddress(link.getAttribute("href") ?? "", project)
    if (!beside) return
    event.preventDefault()
    router.push(beside, { scroll: false })
  }

  return (
    <aside
      ref={panel} aria-label={title} tabIndex={-1}
      className="flex w-[560px] max-w-1/2 shrink-0 flex-col border-l border-border bg-background outline-none max-[900px]:absolute max-[900px]:inset-0 max-[900px]:z-10 max-[900px]:w-full max-[900px]:max-w-none max-[900px]:border-l-0"
    >
      <div className="flex items-center gap-3 border-b border-border py-2 pr-2 pl-5">
        <h2 className="min-w-0 flex-1 truncate text-base font-semibold">{title}</h2>
        <Link href={page} className="shrink-0 text-[13px] text-link underline">Open the page</Link>
        <Button aria-label="Close" onClick={onClose} className="size-8 shrink-0 border-transparent p-0 text-muted-foreground">
          <X aria-hidden className="size-4" />
        </Button>
      </div>
      <div data-narrow onClickCapture={follow} className="min-h-0 flex-1 overflow-y-auto p-5">{children}</div>
    </aside>
  )
}
