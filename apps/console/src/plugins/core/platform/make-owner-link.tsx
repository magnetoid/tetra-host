"use client"

import { useRouter } from "next/navigation"
import { useId, useState } from "react"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import type { OwnerLink } from "@/contract/accounts"
import { api, reasonOf } from "@/lib/api-client"

import { OwnerLinkShown } from "./owner-link-shown"

/** Makes a link for an owner. With `email` it is a new one for somebody who has one already. */
export function MakeOwnerLink({ account, email, another = false }: {
  account: { slug: string; name: string }
  email?: string
  /** Somebody else was sent one already. */
  another?: boolean
}) {
  const router = useRouter()
  const id = useId()
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState("")
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [link, setLink] = useState<OwnerLink | null>(null)
  const wanted = email ?? typed.trim()

  function close() {
    setOpen(false)
    setProblem(null)
  }

  async function make() {
    if (!wanted || busy) return
    setBusy(true)
    setProblem(null)
    try {
      setLink(await api<OwnerLink>(`/admin/accounts/${encodeURIComponent(account.slug)}/owner-link`, { method: "POST", body: { email: wanted } }))
      close()
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Button aria-label={email && `Make a new link for ${email}`} onClick={() => setOpen(true)}>
        {email ? "Make a new link" : another ? "Make a link for another email" : "Make a link for its owner"}
      </Button>
      <ConfirmDialog open={open} disabled={!wanted || busy} onConfirm={make} onClose={close}
        title={email ? `Make a new link for ${email}?` : `Make a link for the owner of ${account.name}`}
        text={email ? "The old link stops working." : "They choose their own name and password."}
        confirm={email ? "Make a new link" : "Make link"}>
        {!email && (
          <div className="mt-4 grid gap-1.5">
            <label htmlFor={id} className="text-[13px] font-medium">{"Owner's email"}</label>
            <Input id={id} type="email" value={typed} autoFocus autoComplete="off" spellCheck={false}
              onChange={(event) => setTyped(event.target.value)} onKeyDown={(event) => event.key === "Enter" && void make()} />
          </div>
        )}
        {problem && <p role="alert" className="mt-3 wrap-anywhere text-status-err">{problem}</p>}
      </ConfirmDialog>
      {link && <OwnerLinkShown link={link} onDone={() => { setLink(null); router.refresh() }} />}
    </>
  )
}
