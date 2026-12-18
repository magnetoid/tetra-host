"use client"

import { toast } from "sonner"

import { Button } from "@/components/ui/button"

export function CopyButton({ text, what }: { text: string; what: string }) {
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      toast(`${what} copied.`)
    } catch {
      toast.error("Your browser didn't allow copying. Select the text and copy it yourself.")
    }
  }
  return <Button aria-label={`Copy ${what}`} onClick={copy}>Copy</Button>
}
