import type { ApiKey } from "@/contract/account"
import { api } from "@/lib/api-server"

import { ApiKeysManager } from "./api-keys-manager"

export async function ApiKeysScreen() {
  const keys = await api<ApiKey[]>("/account/tokens")
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">API keys</h2>
      <p className="mb-5 max-w-[560px] text-muted-foreground">
        {"For the tetra command line, scripts and CI. A key can do what you can, or only look."}
      </p>
      <ApiKeysManager keys={keys} />
    </section>
  )
}
