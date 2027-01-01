"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { SwitchField } from "@/components/ui/switch"
import type { CloudflareAccount, CloudflareAccounts } from "@/contract/domains"
import { api, reasonOf } from "@/lib/api-client"

function aboutOf({ domains, in_use }: CloudflareAccount): string {
  const all = domains === 1 ? "1 domain" : `${domains} domains`
  if (in_use === null) return `${all}. How many are in use can't be told while the mail server doesn't answer.`
  return in_use === 0 ? `${all}, none in use` : `${all}, ${in_use} in use`
}

export function CloudflareAccountList({ accounts }: { accounts: CloudflareAccount[] }) {
  const router = useRouter()
  const [busy, setBusy] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  async function change(account: CloudflareAccount, on: boolean) {
    if (busy) return
    setBusy(account.id)
    setProblem(null)
    try {
      await api<CloudflareAccounts>(`/admin/cloudflare/accounts/${encodeURIComponent(account.id)}`, { method: "PUT", body: { on } })
      toast(on ? `The panel uses ${account.name}.` : `The panel doesn't use ${account.name} any more.`)
      router.refresh()
    } catch (error) {
      setProblem(reasonOf(error))
    }
    setBusy(null)
  }

  return (
    <div className="flex max-w-[640px] flex-col gap-[18px]">
      <ul aria-label="Cloudflare accounts" className="flex flex-col divide-y divide-border rounded-lg border border-border">
        {accounts.map((account) => (
          <li key={account.id} className="p-4">
            <SwitchField
              label={account.name} about={aboutOf(account)} checked={account.on} disabled={busy === account.id}
              onCheckedChange={(on) => change(account, on)}
            />
          </li>
        ))}
      </ul>
      {problem && <Problem>{problem}</Problem>}
    </div>
  )
}
