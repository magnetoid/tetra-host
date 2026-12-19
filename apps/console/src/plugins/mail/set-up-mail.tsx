"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import type { MailSetup } from "@/contract/mail"
import { api, reasonOf } from "@/lib/api-client"

/** A domain without mail: the offer to set it up, or why it can't be. */
export function SetUpMail({ domain, setup, canChange }: { domain: string; setup: MailSetup; canChange: boolean }) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  const [refusal, setRefusal] = useState("")

  async function setUp() {
    setBusy(true)
    setRefusal("")
    try {
      await api("/mail/domains", { method: "POST", body: { domain } })
      router.refresh()
    } catch (error) {
      setRefusal(reasonOf(error))
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="no-mail" className="max-w-[760px]">
      <h2 id="no-mail" className="text-base font-semibold">No mail on {domain} yet</h2>
      {!setup.allowed ? (
        <p className="mt-1.5">
          {setup.reason}{" "}
          {setup.reason.includes("Domains") && <Link href="/domains" className="text-link hover:underline">Go to Domains</Link>}
        </p>
      ) : (
        <>
          <p className="mt-1.5 text-muted-foreground">
            Setting it up adds the MX, SPF, DKIM and DMARC records, so that mail to and from {domain} arrives and isn't taken
            for spam. Then you can add mailboxes and aliases.
          </p>
          {canChange ? (
            <div className="mt-4">
              <Button variant="primary" disabled={busy} onClick={setUp}>Set up mail</Button>
              {refusal && <p role="alert" className="mt-3 text-status-err">{refusal}</p>}
            </div>
          ) : (
            <p className="mt-4">Owners and admins of the team can set up mail here.</p>
          )}
        </>
      )}
    </section>
  )
}
