import Link from "next/link"
import type { ReactNode } from "react"

import type { Backup, BackupItem } from "@/contract/backups"
import type { Role } from "@/contract/plugins"

import { awayOf, hereOf, whenOf } from "./words"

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

/** How the last backup of the panel or of the mail server went. */
export function LastOne({ last }: { last: Backup | null }) {
  return (
    <>
      <p className={last?.status === "error" ? "text-status-err" : undefined}>{whenOf(last)}</p>
      {last && <p className="text-[13px] text-muted-foreground">{`On this server: ${hereOf(last)}. Off the server: ${awayOf(last)}.`}</p>}
      {last?.note && <p className="text-[13px] text-muted-foreground">{last.note}</p>}
      {[last?.error, last?.away_error].filter(Boolean).map((text) => (
        <p key={text} className="text-[13px] text-status-err wrap-anywhere">{text}</p>
      ))}
    </>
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
