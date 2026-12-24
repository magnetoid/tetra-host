import Link from "next/link"
import type { ReactNode } from "react"

import type { BackupItem } from "@/contract/backups"
import type { Role } from "@/contract/plugins"

export function Section({ children }: { children: ReactNode }) {
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Backups</h2>
      {children}
    </section>
  )
}

/** Until a platform admin has set backups up. */
export function NotSetUp({ role }: { role: Role }) {
  return (
    <Section>
      {role === "platform_admin" ? (
        <p className="text-muted-foreground">
          Backups aren't set up yet. <Link href="/admin/backups" className="text-link underline">Set them up in Platform admin</Link>.
        </p>
      ) : (
        <p className="text-muted-foreground">Backups aren't set up yet. Ask the platform's admin.</p>
      )}
    </Section>
  )
}

/** What to know about the last backup of each. */
export function Warnings({ items }: { items: BackupItem[] }) {
  const said = items.flatMap(({ last }) => [
    last?.note, last?.suspicious && "Check this: it is much smaller than the one before.",
  ])
  return [...new Set(said)].map((text) => text && <span key={text} className="block text-[13px] text-status-warn">{text}</span>)
}

/** Where the columns have no titles to see. A screen reader says the title anyway. */
export function Phone({ children }: { children: string }) {
  return <span aria-hidden="true" className="text-muted-foreground @2xl:hidden">{children}</span>
}
