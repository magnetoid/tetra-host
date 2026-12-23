"use client"

import { useEffect, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"

export function CopyButton({ text, what }: { text: string; what: string }) {
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(false), 1600)
    return () => clearTimeout(timer)
  }, [copied])

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      toast(`${what} copied.`)
    } catch {
      toast.error("Your browser didn't allow copying. Select the text and copy it yourself.")
    }
  }
  // Both words take the same place, so the button keeps its width.
  return (
    <Button aria-label={`Copy ${what}`} data-copied={copied || undefined} onClick={copy} className="group inline-grid">
      <span className="col-start-1 row-start-1 transition-[opacity,scale] group-data-copied:scale-90 group-data-copied:opacity-0">Copy</span>
      <span aria-hidden="true" className="col-start-1 row-start-1 flex scale-90 items-center justify-center text-status-ok opacity-0 transition-[opacity,scale] group-data-copied:scale-100 group-data-copied:opacity-100">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="size-4">
          <path d="m3.5 8.5 3 3 6-7" />
        </svg>
      </span>
    </Button>
  )
}
