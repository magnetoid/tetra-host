import type { Backup } from "@/contract/backups"
import type { MailBackups, MailboxBackups, MailboxRestore, MailboxRestoreStarted } from "@/contract/mail"

import { ok, refuse, type Answer } from "./answer"
import type { Store } from "./store"

const MB = 1024 ** 2
const HOUR = 3_600_000

type Held = { address: string; messages: number; bytes: number; quota_bytes: number }

/** Of the whole mail server, the newest first, each with the mailboxes that were in it. */
export type SampleMailBackups = {
  every: number
  made: (Backup & { held: Held[] })[]
  restores: (MailboxRestore & { address: string })[]
}

/** The mailbox that was deleted, and one that came back this morning. */
export const DELETED: Held = { address: "lena@northlight.example", messages: 318, bytes: 96 * MB, quota_bytes: 1024 * MB }

export const heldNow = (store: Pick<Store, "mail">): Held[] =>
  store.mail.mailboxes.map((m) => ({ address: m.username, messages: m.messages, bytes: m.quota_used_bytes, quota_bytes: m.quota_bytes }))

const folderOf = (at: string) =>
  `Restored ${new Date(at).getUTCDate()} ${new Intl.DateTimeFormat("en-US", { month: "short", timeZone: "UTC" }).format(new Date(at))}`

/** `/mail/domains/{domain}/backups` and `/mail/mailboxes/{address}/backups|restore`, or null for any other address. */
export function mailBackups(
  store: Store, method: string, parts: string[], data: Record<string, unknown>, now: Date, makeAgain: (held: Held) => { password: string; note: string } | Answer,
): Answer | null {
  const [, kind, name = "", action] = parts
  const { mail: { mailboxes, domains }, backups: { confirmedAt, storage, mail } } = store
  const standing = { ready: confirmedAt !== null, has_storage: storage.connected }
  const wanted = name.toLowerCase()

  if (method === "GET" && kind === "domains" && action === "backups") {
    if (!domains.some((d) => d.name === wanted)) return refuse(404, "Mail domain not found.")
    const holding = mail.made.filter((b) => b.held.some((h) => h.address.endsWith(`@${wanted}`)))
    const gone = [...new Set(holding.flatMap((b) => b.held.map((h) => h.address)))]
      .filter((address) => address.endsWith(`@${wanted}`) && !mailboxes.some((m) => m.username === address))
    return ok({
      ...standing, last_at: holding[0]?.created_at ?? null, last_away: holding[0]?.away ?? false,
      late: !!holding[0] && now.getTime() - Date.parse(mail.made.find((b) => b.status === "ok")!.created_at) > 2 * mail.every * HOUR,
      deleted: gone.sort().map((address) => ({ address, last_at: holding.find((b) => b.held.some((h) => h.address === address))!.created_at })),
    } satisfies MailBackups)
  }

  if (kind !== "mailboxes" || (action !== "backups" && action !== "restore")) return null
  if (!domains.some((d) => wanted.endsWith(`@${d.name}`))) return refuse(404, "Mailbox not found.")
  const its = mail.made.flatMap((b) => b.held.filter((h) => h.address === wanted).map((held) => ({ b, held })))
  const restores = mail.restores.filter((r) => r.address === wanted)
  const shown = ({ address: _, ...rest }: SampleMailBackups["restores"][number]): MailboxRestore => rest

  if (method === "GET" && action === "backups") {
    const answer: MailboxBackups = structuredClone({
      ...standing, last_at: its[0]?.b.created_at ?? null, last_away: its[0]?.b.away ?? false,
      backups: its.map(({ b, held }) => ({
        id: b.id, created_at: b.created_at, messages: held.messages, bytes: held.bytes, here: b.here, away: b.away,
      })),
      restores: restores.map(shown),
    })
    // One step further each time it is looked at.
    for (const r of restores) {
      if (r.status === "running") Object.assign(r, { status: "ok", messages: its.find(({ b }) => b.created_at === r.backup_at)?.held.messages ?? null, finished_at: now.toISOString() })
      if (r.status === "waiting") {
        const folder = folderOf(r.backup_at!)
        const same = restores.filter((other) => other.folder.startsWith(folder)).length
        Object.assign(r, { status: "running", folder: same ? `${folder} ${same + 1}` : folder })
      }
    }
    return ok(answer)
  }
  if (method === "POST" && action === "restore") {
    const from = its.find(({ b }) => b.id === data.backup_id)
    if (!from) return refuse(409, "This mailbox isn't in that backup.")
    if (restores.some((r) => r.status === "waiting" || r.status === "running")) return refuse(409, "Mail is being brought back to this mailbox already.")
    const there = mailboxes.find((m) => m.username === wanted)
    if (there && !there.active) return refuse(409, "This mailbox is switched off. Switch it on first.")
    const made = there ? { password: "", note: "" } : makeAgain(from.held)
    if ("status" in made) return made
    const restore = {
      address: wanted, id: `mr-${store.counter++}`, folder: "", status: "waiting" as const, error: "",
      messages: null, backup_at: from.b.created_at, created_at: now.toISOString(), finished_at: null,
    }
    mail.restores.unshift(restore)
    return ok({ restore: shown(restore), ...made } satisfies MailboxRestoreStarted, 202)
  }
  return null
}
