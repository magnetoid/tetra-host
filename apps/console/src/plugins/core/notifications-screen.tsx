import type { Webhook } from "@/contract/account"
import { api } from "@/lib/api-server"

import { WebhooksManager } from "./webhooks-manager"

/** The team's webhooks: the panel calls an address when a deployment goes live or fails. */
export async function NotificationsScreen() {
  const hooks = await api<Webhook[]>("/account/notifications")
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Notifications</h2>
      <p className="mb-5 max-w-[560px] text-muted-foreground">
        The panel calls these addresses when something happens, for a chat channel or your own tools.
      </p>
      <WebhooksManager hooks={hooks} />
    </section>
  )
}
