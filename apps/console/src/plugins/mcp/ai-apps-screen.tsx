import type { AiApps } from "@/contract/ai-apps"
import { api } from "@/lib/api-server"

import { AiAppsManager } from "./ai-apps-manager"

/** The AI apps that act for the signed-in person, such as Claude. */
export async function AiAppsScreen() {
  const { address, signIn, keys } = await api<AiApps>("/console/ai-apps")
  return (
    <div className="grid max-w-[720px] grid-cols-[minmax(0,1fr)] gap-10">
      <AiAppsManager address={address} signIn={signIn} keys={keys} />
    </div>
  )
}
