"use client"

import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react"

import { AuthPage } from "@/components/auth/auth-page"
import { AiAppMayChoice } from "@/components/connect/ai-app-may-choice"
import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import type { AiAppApproved, AiAppRequest } from "@/contract/ai-app-request"
import type { AiAppMay } from "@/contract/ai-apps"
import { api, reasonOf } from "@/lib/api-client"
import { leaveForApp } from "@/lib/leave-for"
import { signInAddress } from "@/lib/safe-next"
import { signOut } from "@/lib/sign-out"

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[60px_minmax(0,1fr)] gap-3">
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="min-w-0 wrap-anywhere">{children}</dd>
    </div>
  )
}

const LOOK_MS = 1000

/**
 * True once the page has been in front for a moment. Another site can lay a window over this one, ask for a double
 * click and close it after the first half: the second would land on "Connect" before anybody has read a word.
 */
function useSeen(): boolean {
  const [seen, setSeen] = useState(false)
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    function startAgain() {
      clearTimeout(timer)
      setSeen(false)
      if (document.visibilityState === "visible" && document.hasFocus()) timer = setTimeout(() => setSeen(true), LOOK_MS)
    }
    startAgain()
    window.addEventListener("focus", startAgain)
    window.addEventListener("blur", startAgain)
    document.addEventListener("visibilitychange", startAgain)
    return () => {
      clearTimeout(timer)
      window.removeEventListener("focus", startAgain)
      window.removeEventListener("blur", startAgain)
      document.removeEventListener("visibilitychange", startAgain)
    }
  }, [])
  return seen
}

/** Asks the signed-in person whether an AI app may connect. Nobody is sent anywhere before a click. */
export function ConnectApp({ asked, query }: { asked: AiAppRequest; query: string }) {
  const seen = useSeen()
  const sending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState(asked.name)
  const [may, setMay] = useState<AiAppMay>("look")
  const [problem, setProblem] = useState<string | null>(null)

  function leave(address: string): boolean {
    try {
      leaveForApp(address)
      return true
    } catch {
      setProblem("The app's address can't be opened. Nothing was sent to it.")
      return false
    }
  }

  async function connect(event: FormEvent) {
    event.preventDefault()
    if (!seen || sending.current || !name.trim()) return
    sending.current = true
    setBusy(true)
    setProblem(null)
    try {
      const body = { query, personId: asked.person.id, name: name.trim(), may }
      const { address } = await api<AiAppApproved>("/console/ai-apps/approve", { method: "POST", body })
      // The button stays off while the app's page loads.
      if (leave(address)) return
    } catch (error) {
      setProblem(reasonOf(error))
    }
    sending.current = false
    setBusy(false)
  }

  if (asked.problem) {
    return (
      <AuthPage title={`${asked.app} can't connect`}>
        <dl className="mb-4"><Fact name="Website">{asked.host}</Fact></dl>
        <p className="mb-6">{asked.problem}</p>
        <Problem className="mb-4">{problem}</Problem>
        <Button onClick={() => leave(asked.cancel)}>Go back</Button>
      </AuthPage>
    )
  }
  return (
    <AuthPage title={`Connect ${asked.app} to Tetra?`}>
      <dl className="grid gap-2.5">
        <Fact name="App">{asked.app}</Fact>
        <Fact name="Website">
          {asked.host}
          {asked.goesTo && <span className="mt-1 block font-medium">{`Goes to ${asked.goesTo}`}</span>}
          {asked.local && (
            <span className="block">This goes to a program on this computer. Go on only if you just started it there.</span>
          )}
        </Fact>
        <Fact name="You">
          {asked.person.email}<span className="text-muted-foreground">{`, team ${asked.person.team}`}</span>
          <Button
            variant="link" className="block text-[13px]" disabled={busy}
            onClick={() => signOut(setProblem, signInAddress(`/connect?${query}`))}
          >
            Use another account
          </Button>
        </Fact>
      </dl>
      <form onSubmit={connect} className="mt-6 grid gap-[18px]">
        <Field label="Name" className="font-medium">
          <Input value={name} maxLength={60} onChange={(event) => setName(event.target.value)} className="font-normal" />
        </Field>
        <div>
          <AiAppMayChoice only={asked.may} value={may} onChange={setMay} />
          {!asked.may.includes("change") && (
            <p className="mt-2.5 text-[13px] text-muted-foreground">Your team lets AI apps only look.</p>
          )}
        </div>
        <div className="grid gap-1 text-[13px] text-muted-foreground">
          <p>What it reads, such as names, addresses and logs, goes to the company that runs it.</p>
          <p>{"It ends when you disconnect it, when it isn't used for 90 days, or after a year."}</p>
        </div>
        <Problem>{problem}</Problem>
        <div className="flex gap-2">
          <Button type="submit" variant="primary" disabled={!seen || busy || !name.trim()}>Connect</Button>
          <Button disabled={busy} onClick={() => leave(asked.cancel)}>Cancel</Button>
        </div>
      </form>
    </AuthPage>
  )
}
