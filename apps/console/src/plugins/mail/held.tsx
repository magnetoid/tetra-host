"use client"

import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import type { HeldMessage } from "@/contract/mail"
import { formatDayTime } from "@/lib/format"

import type { Send } from "./mail-domain"

type Asking = { what: "release" | "delete"; message: HeldMessage } | null

/** Messages to this domain held back as spam. */
export function Held({ held, canChange, send }: { held: HeldMessage[]; canChange: boolean; send: Send }) {
  const [asking, setAsking] = useState<Asking>(null)

  async function act() {
    const { what, message } = asking!
    setAsking(null)
    try {
      await (what === "release"
        ? send("POST", "/mail/quarantine/actions", { ids: [message.id], action: "release" }, "It's on its way to the mailbox.")
        : send("POST", "/mail/quarantine/delete", { ids: [message.id] }, "The message is deleted."))
    } catch (error) {
      toast.error((error as Error).message)
    }
  }

  return (
    <section aria-labelledby="held">
      <h2 id="held" className="mb-1 text-base font-semibold">Held messages</h2>
      <p className="mb-3 text-muted-foreground">Mail taken for spam. It is deleted on its own after a while.</p>
      {held.length === 0 ? <p className="border-t border-border py-4">None held.</p> : (
        <ul aria-labelledby="held" className="border-t border-border">
          {held.map((m) => (
            <li key={m.id} className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-b border-border py-3">
              <div className="min-w-0 flex-[1_1_280px]">
                <div className="font-medium wrap-anywhere">{m.subject || "No subject"}</div>
                <div className="text-[13px] wrap-anywhere text-muted-foreground">
                  From {m.sender} to {m.rcpt}{m.created > 0 && `, ${formatDayTime(new Date(m.created * 1000))}`}
                </div>
              </div>
              {canChange && (
                <div className="flex gap-2">
                  <Button aria-label={`Release ${m.subject || "the message"} to ${m.rcpt}`} onClick={() => setAsking({ what: "release", message: m })}>Release</Button>
                  <Button variant="danger" aria-label={`Delete ${m.subject || "the message"} to ${m.rcpt}`} onClick={() => setAsking({ what: "delete", message: m })}>Delete</Button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <ConfirmDialog
        open={asking !== null}
        danger={asking?.what === "delete"}
        title={asking?.what === "release" ? `Let ${asking.message.rcpt} have this message?` : "Delete this message?"}
        text={asking?.what === "release"
          ? "Release it only if you know the sender. Spam can carry links that steal passwords."
          : "It can't be got back."}
        confirm={asking?.what === "release" ? "Release" : "Delete"}
        onConfirm={act}
        onClose={() => setAsking(null)}
      />
    </section>
  )
}
