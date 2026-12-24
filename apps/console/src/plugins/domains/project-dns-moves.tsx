"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { api, reasonOf } from "@/lib/api-client"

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

/** Domains that no project uses, to bring into this one. `base` is the address of the project's DNS. */
export function BringDomainHere({ base, domains, canChange }: { base: string; domains: string[]; canChange: boolean }) {
  const { busy, change } = useChange()
  return (
    <section aria-labelledby="dns-unlinked" className="max-w-[760px]">
      <h2 id="dns-unlinked" className="text-base font-semibold">Domains in no project</h2>
      <p className="mt-1 mb-3 text-muted-foreground">Moving one here changes only where it is managed.</p>
      <ul aria-labelledby="dns-unlinked" className="border-t border-border">
        {domains.map((name) => (
          <li key={name} className="flex flex-wrap items-center gap-3 border-b border-border py-3">
            <div className="mr-auto min-w-0 font-medium wrap-anywhere">{name}</div>
            {canChange && (
              <Button
                aria-label={`Move here: ${name}`} disabled={busy}
                onClick={() => change("POST", `${base}/${encodeURIComponent(name)}/move`, `${name} is now in this project.`)}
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

/** Takes a domain out of the project. Nothing is deleted, so it isn't asked twice. */
export function LetDomainGo({ base, domain }: { base: string; domain: string }) {
  const { busy, change } = useChange()
  return (
    <Button
      disabled={busy}
      onClick={() => change("DELETE", `${base}/${encodeURIComponent(domain)}`, `${domain} is no longer in this project. Its records stay.`)}
    >
      Take out of project
    </Button>
  )
}
