import { Cloud } from "lucide-react"

import { Empty } from "@/components/ui/empty"
import type { CloudflareAccounts } from "@/contract/domains"
import { api } from "@/lib/api-server"

import { CloudflareAccountList } from "./cloudflare-accounts"

/** Which of the accounts that the panel's token can see it uses. */
export async function CloudflareScreen() {
  const { configured, accounts } = await api<CloudflareAccounts>("/admin/cloudflare/accounts")
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Cloudflare</h2>
      <p className="mb-5 max-w-[640px] text-muted-foreground">
        The panel&apos;s key for Cloudflare can see these accounts. The domains of an account that is off aren&apos;t shown anywhere
        in the panel, except those that are already in use. Nothing changes at Cloudflare.
      </p>
      {accounts.length > 0 ? (
        <CloudflareAccountList accounts={accounts} />
      ) : (
        <Empty icon={Cloud} title={configured ? "No domains yet" : "Cloudflare isn't connected"}>
          {configured ? "An account is listed here once it has a domain." : "Set CLOUDFLARE_API_TOKEN on the server first."}
        </Empty>
      )}
    </section>
  )
}
