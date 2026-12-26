import Link from "next/link"

import type { MailBackups } from "@/contract/mail"
import type { Role } from "@/contract/plugins"
import { formatDayTime } from "@/lib/format"

/** When this domain's mail was last backed up. Never a time that isn't known. */
export function LastBackup({ backups, role }: { backups: MailBackups; role: Role }) {
  if (backups.last_at) {
    return (
      <>
        {`Last backup ${formatDayTime(backups.last_at)}${backups.last_away ? "" : ", only on this server"}.`}
        {backups.late && <span className="text-status-warn"> There should be a newer one.</span>}
      </>
    )
  }
  return (
    <>
      Mail isn't backed up yet.
      {!backups.ready && role === "platform_admin" && (
        <>{" "}<Link href="/admin/backups" className="text-link underline">Set backups up in Platform admin</Link>.</>
      )}
    </>
  )
}
