"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { useRefreshWhile } from "@/components/project/use-refresh-while"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Select } from "@/components/ui/select"
import type { MailServerBackups } from "@/contract/backups"
import { api, reasonOf } from "@/lib/api-client"
import { formatDayTime } from "@/lib/format"

import { LastOne } from "./parts"
import { isBusy } from "./words"

/** The backup of all mail: every mailbox of every team, and what Mailcow needs to work again. */
export function MailBackup({ mail }: { mail: MailServerBackups }) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  const last = mail.backups[0] ?? null
  const good = mail.backups.find((b) => b.status === "ok")
  useRefreshWhile(mail.backups.some(isBusy))

  async function change(method: "POST" | "PUT", done: string, body?: object) {
    setBusy(true)
    try {
      await api("/admin/backups/mail", { method, body })
      toast(done)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card aria-labelledby="mail-backup">
      <h3 id="mail-backup" className="mb-1.5 font-semibold">The mail server</h3>
      {mail.found === false ? (
        <>
          <p className="text-muted-foreground">Mailcow isn't on this server, so the panel doesn't back up its mail.</p>
          {good && <p className="mt-1.5 text-[13px] text-muted-foreground">{`The last backup is from ${formatDayTime(good.created_at)}.`}</p>}
        </>
      ) : (
        <div className="flex flex-wrap items-start gap-3">
          <div className="mr-auto min-w-0 basis-[260px]">
            <LastOne last={last} />
            {last?.status === "error" && (
              <p className="text-[13px] text-status-err">
                {good ? `The last good one is from ${formatDayTime(good.created_at)}.` : "None of the last ones was good."}
              </p>
            )}
            {mail.problem && <p role="status" className="text-[13px] text-status-err wrap-anywhere">{mail.problem}</p>}
          </div>
          <Select
            aria-label="How often mail is backed up" value={mail.every_hours} disabled={busy}
            onChange={(e) => change("PUT", "Saved.", { every_hours: Number(e.target.value) })}
          >
            <option value={6}>Every 6 hours</option>
            <option value={24}>Once a day</option>
          </Select>
          <Button
            disabled={busy || last?.status === "waiting" || last?.status === "running"}
            onClick={() => change("POST", "The backup of the mail server has started.")}
          >
            Back up now
          </Button>
        </div>
      )}
    </Card>
  )
}
