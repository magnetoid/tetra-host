import type { AuditPage } from "@/contract/platform"
import { api } from "@/lib/api-server"

import { AuditList } from "./audit-list"

export async function AuditScreen() {
  const first = await api<AuditPage>("/audit?limit=50")
  return (
    <section>
      <h2 className="mb-1.5 text-base font-semibold">Audit log</h2>
      <p className="mb-5 text-muted-foreground">Every recorded change on the platform, newest first.</p>
      <AuditList first={first} />
    </section>
  )
}
