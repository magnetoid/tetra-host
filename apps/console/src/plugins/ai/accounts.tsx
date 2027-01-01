"use client"

import { useState } from "react"
import { toast } from "sonner"

import { SwitchField } from "@/components/ui/switch"
import type { AiAccount } from "@/contract/llm-models"
import { api, reasonOf } from "@/lib/api-client"

/** Which accounts may use the models. */
export function Accounts({ initial }: { initial: AiAccount[] }) {
  const [accounts, setAccounts] = useState(initial)
  const [busy, setBusy] = useState<string | null>(null)

  async function change({ account }: AiAccount, on: boolean) {
    setBusy(account)
    try {
      const changed = await api<AiAccount>("/admin/ai/accounts", { method: "PUT", body: { account, on } })
      setAccounts((now) => now.map((a) => (a.account === account ? changed : a)))
      toast(on ? `${changed.name} may use the models.` : `${changed.name} can no longer use the models.`)
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy(null)
  }

  return (
    <section aria-labelledby="ai-accounts" className="rounded-2xl border border-border p-4">
      <h2 id="ai-accounts" className="font-semibold">Who may use them</h2>
      <p className="mt-1 mb-4 max-w-[640px] text-muted-foreground">
        Let in only accounts of your own. OpenRouter's terms don't allow selling access to its models on, unless it agrees in writing.
      </p>
      <div className="grid gap-3">
        {accounts.map((account) => (
          <SwitchField
            key={account.account} label={account.name} about={account.always ? "The platform's own account." : undefined}
            checked={account.on} disabled={account.always || busy !== null} onCheckedChange={(on) => change(account, on)}
          />
        ))}
      </div>
    </section>
  )
}
