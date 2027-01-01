"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useId, useState } from "react"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import type { MailSetup } from "@/contract/mail"
import { api, reasonOf } from "@/lib/api-client"

/** A domain without mail: the offer to set it up, or why it can't be. Its mail then belongs to `project`, if any. */
export function SetUpMail({
  domain, setup, canChange, project,
}: {
  domain: string
  setup: MailSetup
  canChange: boolean
  project?: string
}) {
  const heading = useId()
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  const [refusal, setRefusal] = useState("")

  async function setUp() {
    setBusy(true)
    setRefusal("")
    try {
      await api("/mail/domains", { method: "POST", body: { domain, ...(project && { project }) } })
      router.refresh()
    } catch (error) {
      setRefusal(reasonOf(error))
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby={heading} className="max-w-[760px]">
      <h2 id={heading} className="text-base font-semibold">No mail on {domain} yet</h2>
      {!setup.allowed ? (
        <p className="mt-1.5">
          {setup.reason}{" "}
          {setup.reason.includes("Domains") && <Link href="/domains" className="text-link underline">Go to Domains</Link>}
        </p>
      ) : (
        <>
          <p className="mt-1.5 text-muted-foreground">
            Setting it up adds the MX, SPF, DKIM and DMARC records, so that mail to and from {domain} arrives and isn't taken
            for spam. Then you can add mailboxes and aliases. If the domain already gets its mail somewhere else, that goes on:
            you change its MX and SPF records yourself when you want the mail to come here.
          </p>
          {canChange ? (
            <div className="mt-4">
              <Button variant="primary" disabled={busy} onClick={setUp}>Set up mail</Button>
              <Problem className="mt-3">{refusal}</Problem>
            </div>
          ) : (
            <p className="mt-4">Owners and admins of the team can set up mail here.</p>
          )}
        </>
      )}
    </section>
  )
}
