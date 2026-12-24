"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import type { ProjectMailDomain } from "@/contract/mail"
import { api, reasonOf } from "@/lib/api-client"

const base = (project: string, domain: string) =>
  `/console/projects/${encodeURIComponent(project)}/mail/${encodeURIComponent(domain)}`

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

function useChange() {
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  async function change(method: "POST" | "DELETE", path: string, done: string) {
    if (busy) return
    setBusy(true)
    try {
      await api(path, { method })
      toast(done)
      router.refresh()
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy(false)
  }
  return { busy, change }
}

/** The team's mail domains of no project, to bring into this one. */
export function BringMailHere({ project, domains, canChange }: { project: string; domains: ProjectMailDomain[]; canChange: boolean }) {
  const { busy, change } = useChange()
  return (
    <section aria-labelledby="mail-unlinked" className="max-w-[760px]">
      <h2 id="mail-unlinked" className="text-base font-semibold">Mail domains in no project</h2>
      <p className="mt-1 mb-3 text-muted-foreground">Moving one here changes only where it is managed. Mail goes on arriving.</p>
      <ul aria-labelledby="mail-unlinked" className="border-t border-border">
        {domains.map(({ name, mailboxes, aliases }) => (
          <li key={name} className="flex flex-wrap items-center gap-3 border-b border-border py-3">
            <div className="mr-auto min-w-0">
              <div className="font-medium wrap-anywhere">{name}</div>
              <div className="text-[13px] text-muted-foreground">
                {count(mailboxes, "mailbox", "mailboxes")}, {count(aliases, "alias", "aliases")}
              </div>
            </div>
            {canChange && (
              <Button
                aria-label={`Move here: ${name}`} disabled={busy}
                onClick={() => change("POST", `${base(project, name)}/move`, `The mail of ${name} is now in this project.`)}
              >
                Move here
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}

/** Takes a mail domain out of the project. Nothing is deleted, so it isn't asked twice. */
export function LetMailGo({ project, domain }: { project: string; domain: string }) {
  const { busy, change } = useChange()
  return (
    <Button
      disabled={busy}
      onClick={() => change("DELETE", base(project, domain), `The mail of ${domain} is no longer in this project. Its mailboxes stay.`)}
    >
      Take out of project
    </Button>
  )
}
