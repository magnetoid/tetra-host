import { Meter } from "@/components/ui/meter"
import type { MailUsage } from "@/contract/mail"

import { gb } from "./rules"

/** What the team's plan allows for mail, and how much of it is used. */
export function UsageLine({ usage }: { usage: MailUsage }) {
  return (
    <div>
      <p className="mb-2">
        {usage.unlimited
          ? `${usage.mailboxes_used} mailboxes, ${gb(usage.storage_mb_used)} given to mailboxes`
          : `${usage.mailboxes_used} of ${usage.mailboxes_limit} mailboxes, ${gb(usage.storage_mb_used).replace(" GB", "")} of ${gb(usage.storage_mb_limit)} given to mailboxes`}
      </p>
      {!usage.unlimited && (
        <Meter label="Mail storage given to mailboxes" used={usage.storage_mb_used} of={usage.storage_mb_limit} className="max-w-[420px]" />
      )}
      <p className="mt-1.5 text-[13px] text-muted-foreground">Counts all mailboxes of your team, on every domain.</p>
    </div>
  )
}
