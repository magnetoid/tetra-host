"use client"

import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import type { ToGitHub } from "@/contract/github"
import { api, reasonOf } from "@/lib/api-client"
import { leaveForGitHub } from "@/lib/leave-for"

/** Goes to GitHub and comes back to this page. `choose` opens the page there where repositories are picked. */
export function ConnectButton({ label, choose = false, variant }: { label: string; choose?: boolean; variant?: "primary" }) {
  const [busy, setBusy] = useState(false)

  async function go() {
    setBusy(true)
    try {
      const here = new URL(window.location.href)
      here.searchParams.delete("github")
      // Stays busy until the other page is there.
      leaveForGitHub(await api<ToGitHub>("/github/connect", { method: "POST", body: { backTo: here.pathname + here.search, choose } }))
    } catch (error) {
      toast.error(reasonOf(error))
      setBusy(false)
    }
  }

  return <Button variant={variant} disabled={busy} onClick={go}>{label}</Button>
}
