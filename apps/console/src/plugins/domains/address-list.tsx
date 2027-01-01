"use client"

import Link from "next/link"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { StatusDot } from "@/components/project/status-dot"
import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import type { Address } from "@/contract/domains"
import { api, reasonOf } from "@/lib/api-client"

import { RecordsToAdd } from "./records-to-add"

const STATES = {
  waiting: { words: "Waiting for proof", tone: "off" },
  connecting: { words: "Connecting", tone: "live" },
  live: { words: "Live", tone: "ok" },
} as const

/** Own addresses with their true state, and what is still missing. */
export function AddressList({
  label,
  addresses,
  places = {},
  canChange,
  onChange,
}: {
  label: string
  addresses: Address[]
  /** Where each opens, by id, on a page that isn't about one app. */
  places?: Record<string, { text: string; href: string }>
  canChange: boolean
  onChange: (addresses: Address[]) => void
}) {
  const sending = useRef(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [refusal, setRefusal] = useState<{ id: string; text: string } | null>(null)
  const [removing, setRemoving] = useState<Address | null>(null)
  const [typed, setTyped] = useState("")

  async function check(address: Address) {
    if (sending.current) return
    sending.current = true
    setBusy(address.id)
    setRefusal(null)
    try {
      const now = await api<Address>(`/domains/${encodeURIComponent(address.id)}/verify`, { method: "POST" })
      onChange(addresses.map((a) => (a.id === now.id ? now : a)))
      toast(now.state === "live" ? `${now.hostname} is live.` : `${now.hostname} was checked. It isn't live yet.`)
    } catch (error) {
      setRefusal({ id: address.id, text: reasonOf(error) })
    }
    sending.current = false
    setBusy(null)
  }

  async function remove() {
    if (!removing || typed.trim().toLowerCase() !== removing.hostname || sending.current) return
    sending.current = true
    try {
      const { message } = await api<{ message: string }>(`/domains/${encodeURIComponent(removing.id)}`, { method: "DELETE" })
      onChange(addresses.filter((a) => a.id !== removing.id))
      toast(message)
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setRemoving(null)
    sending.current = false
  }

  return (
    <>
      <ul aria-label={label} className="border-t border-border">
        {addresses.map((a) => {
          const { words, tone } = STATES[a.state]
          return (
            <li key={a.id} className="border-b border-border py-4">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                <div className="min-w-0 flex-[1_1_260px]">
                  <div className="font-medium wrap-anywhere">
                    {a.state === "live" ? (
                      <a href={`https://${a.hostname}`} target="_blank" rel="noreferrer" className="text-link hover:underline">
                        {a.hostname}<span className="sr-only"> (opens in a new tab)</span>
                      </a>
                    ) : a.hostname}
                  </div>
                  {places[a.id] && (
                    <Link href={places[a.id].href} className="text-[13px] text-link wrap-anywhere hover:underline">{places[a.id].text}</Link>
                  )}
                </div>
                <div className="flex items-center gap-2"><StatusDot tone={tone} />{words}</div>
                {canChange && (
                  <div className="flex gap-2">
                    {a.state !== "live" && (
                      <Button aria-label={`Check again: ${a.hostname}`} disabled={busy !== null} onClick={() => check(a)}>
                        {busy === a.id ? "Checking" : "Check again"}
                      </Button>
                    )}
                    <Button
                      variant="danger" aria-label={`Delete ${a.hostname}`}
                      onClick={() => { setTyped(""); setRemoving(a) }}
                    >
                      Delete
                    </Button>
                  </div>
                )}
              </div>
              {a.reason && <p className="mt-2 text-muted-foreground">{a.reason}</p>}
              {refusal?.id === a.id && <Problem className="mt-2">{refusal.text}</Problem>}
              {(a.state === "waiting" || (a.state === "connecting" && a.points_here === false)) && (
                <div className="mt-3 max-w-[640px]"><RecordsToAdd address={a} /></div>
              )}
            </li>
          )
        })}
      </ul>
      <ConfirmDialog
        open={removing !== null}
        title={`Delete ${removing?.hostname}?`}
        text="It stops opening the app. The app and its other addresses stay."
        confirm="Delete"
        danger
        disabled={typed.trim().toLowerCase() !== removing?.hostname}
        onConfirm={remove}
        onClose={() => setRemoving(null)}
      >
        <Field label={<>Type {removing?.hostname} to confirm</>} className="mt-4 wrap-anywhere">
          <Input
            value={typed} autoComplete="off" spellCheck={false} autoCapitalize="none"
            onChange={(event) => setTyped(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && void remove()}
          />
        </Field>
      </ConfirmDialog>
    </>
  )
}
