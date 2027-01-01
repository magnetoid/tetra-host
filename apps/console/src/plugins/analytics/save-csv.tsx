"use client"

import { Download } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { download, reasonOf } from "@/lib/api-client"

export function SaveCsv({ address }: { address: string }) {
  const [saving, setSaving] = useState(false)
  async function save() {
    setSaving(true)
    try {
      await download(address, "analytics.csv")
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setSaving(false)
    }
  }
  return (
    <Button onClick={save} disabled={saving} aria-label="Download as CSV">
      <Download aria-hidden="true" className="size-4" /> CSV
    </Button>
  )
}
