"use client"

import { useState } from "react"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { CopyButton } from "@/components/ui/copy-button"
import type { MailDomainDetail, MailRecordCheck, RecordsAdded } from "@/contract/mail"

import type { Send } from "./mail-domain"

const WHY: Record<string, string> = {
  MX: "Brings mail for the domain here",
  SPF: "Says which servers may send its mail",
  DKIM: "Signs the mail it sends",
  DMARC: "Tells others what to do with mail that fails the other two",
}

const kindOf = (r: MailRecordCheck) =>
  r.type === "MX" ? "MX" : r.name.startsWith("_dmarc.") ? "DMARC" : r.name.includes("._domainkey.") ? "DKIM" : "SPF"

const stateOf = (r: MailRecordCheck) =>
  r.unknown ? "unknown" : r.state

const SAID: Record<string, string> = {
  ok: "In place",
  missing: "Missing",
  different: "Different",
  unknown: "Couldn't be checked",
}

/** One that couldn't be asked for may well be there. */
const TONE: Record<string, string> = {
  ok: "text-status-ok",
  missing: "text-status-err",
  different: "text-status-err",
  unknown: "text-status-warn",
}

/** The records mail needs in DNS, and how each stands. */
export function MailRecords({
  detail, keptHere, canChange, send,
}: {
  detail: MailDomainDetail
  keptHere: boolean
  canChange: boolean
  send: Send
}) {
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  const { records, domain } = detail
  const missing = records.some((r) => r.state === "missing")

  async function addMissing() {
    setBusy(true)
    setProblem("")
    try {
      const answer = await send<RecordsAdded>("POST", `/mail/domains/${encodeURIComponent(domain)}/records`)
      const added = answer?.dns_records?.filter((r) => r.status === "created").length ?? 0
      if (added === 0) setProblem("Nothing was added. Check the records below.")
    } catch (error) {
      setProblem((error as Error).message)
    }
    setBusy(false)
  }

  return (
    <section aria-labelledby="mail-dns">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 id="mail-dns" className="mr-auto text-base font-semibold">DNS for mail</h2>
        {keptHere && canChange && missing && (
          <Button variant="primary" disabled={busy} onClick={addMissing}>Add missing records</Button>
        )}
      </div>
      <p className="mb-3 text-muted-foreground">
        {keptHere
          ? canChange
            ? "This domain's DNS is kept here, so the missing records can be added for you."
            : "This domain's DNS is kept here. An owner or admin can add missing records."
          : `Add these records where you keep the DNS of ${domain}. It can take an hour before they count.`}
      </p>
      <Problem className="mb-3">{problem}</Problem>
      <ul aria-labelledby="mail-dns" className="border-t border-border">
        {records.map((r) => {
          const state = stateOf(r)
          return (
            <li key={`${r.type} ${r.name}`} data-state={state} className="grid gap-1.5 border-b border-border py-3">
              <div className="flex flex-wrap items-baseline gap-x-3">
                <span className="font-medium">{kindOf(r)}</span>
                <span className="text-[13px] text-muted-foreground">{WHY[kindOf(r)]}.</span>
                <span className={`ml-auto text-[13px] font-medium ${TONE[state]}`}>{SAID[state]}</span>
              </div>
              <Line label="Type" text={r.type === "MX" ? "MX, priority 10" : r.type} />
              <Line label="Name" text={r.name} copy={!keptHere && state !== "ok" ? `name of the ${r.type} record ${r.name}` : ""} />
              <Line label="Value" text={r.wanted} copy={!keptHere && state !== "ok" ? `value of the ${r.type} record ${r.name}` : ""} />
              {state === "different" && (
                <p className="text-[13px] text-muted-foreground wrap-anywhere">
                  Now it says {r.found.join(" and ")}. Change it to the value above: a second one beside it would break both.
                </p>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function Line({ label, text, copy = "" }: { label: string; text: string; copy?: string }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <span className="w-12 text-[13px] text-muted-foreground">{label}</span>
      <span className="min-w-0 flex-[1_1_180px] font-mono text-[13px] wrap-anywhere">{text}</span>
      {copy && <CopyButton text={text} what={copy} />}
    </div>
  )
}
