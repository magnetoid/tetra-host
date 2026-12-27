"use client"

import { useEffect, useRef, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { CopyButton } from "@/components/ui/copy-button"
import type { RepositoryCheck, RepositoryKey } from "@/contract/repositories"
import { api, reasonOf } from "@/lib/api-client"
import { cn } from "@/lib/cn"

type Props = {
  /** Its address, as it was typed. */
  repository: string
  canChange: boolean
  /** What is known already. Without it, the key is asked for. */
  start?: RepositoryKey
  /** The panel can read it now, or somebody did something about why it can't. */
  onProgress?: () => void
  /** Under the fields of a form that is still being filled in, not on a page of its own. */
  inForm?: boolean
  /** Asks the Git host at once, not only when somebody presses Check access. */
  checkFirst?: boolean
}

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })
const HOSTS: Record<string, string> = { "github.com": "GitHub", "gitlab.com": "GitLab", "bitbucket.org": "Bitbucket" }
const hostOf = (addUrl: string) => (addUrl ? HOSTS[new URL(addUrl).hostname] : undefined)
const COLORS = { ok: "text-status-ok", warn: "text-status-warn", err: "text-status-err" }
const found = ({ readable, reason, message }: RepositoryCheck) => ({
  color: COLORS[!readable ? "err" : reason ? "warn" : "ok"],
  text: message,
})

/** In an app's settings: another repository that was just saved is checked by itself, as in the form of a new app. */
export function AppRepositoryKey({ repository, canChange }: Pick<Props, "repository" | "canChange">) {
  const [opened] = useState(repository)
  return (
    <RepositoryKeyPart key={repository} repository={repository} canChange={canChange} checkFirst={repository !== opened} />
  )
}

/** The deploy key with which the panel reads a private repository: made here, pasted at the Git host, then checked. */
export function RepositoryKeyPart({ repository, canChange, start, onProgress, inForm = false, checkFirst = false }: Props) {
  const [key, setKey] = useState<RepositoryKey | null>(start ?? null)
  const [busy, setBusy] = useState(checkFirst)
  const [result, setResult] = useState<{ color: string; text: string } | null>(null)
  const [asking, setAsking] = useState<"host" | "remove" | null>(null)
  const newKey = useRef<HTMLDivElement>(null)
  const madeNow = useRef(false)

  const waiting = key?.waiting?.fingerprint
  useEffect(() => {
    // The button that made it may be gone, and with it the place of whoever uses a keyboard.
    if (madeNow.current) newKey.current?.focus()
    madeNow.current = false
  }, [waiting])

  useEffect(() => {
    if (start || !repository) return
    let wanted = true
    async function look() {
      const known = await api<RepositoryKey>(`/repositories/key?${new URLSearchParams({ repository })}`)
      if (!wanted) return
      // Shown at once: a Git host may take a while to answer.
      setKey(known)
      if (!checkFirst) return
      try {
        const answer = await api<RepositoryCheck>("/repositories/check", { method: "POST", body: { repository } })
        if (!wanted) return
        setKey(answer.key)
        setResult(found(answer))
      } catch (error) {
        if (wanted) setResult({ color: COLORS.err, text: reasonOf(error) })
      }
      if (wanted) setBusy(false)
    }
    // Without the key, the rest of the page still works.
    look().catch(() => {})
    return () => {
      wanted = false
    }
  }, [repository, start, checkFirst])

  async function run(work: () => Promise<void>) {
    setAsking(null)
    setBusy(true)
    try {
      await work()
    } catch (error) {
      toast.error(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  const make = () =>
    run(async () => {
      const made = await api<RepositoryKey>("/repositories/key", { method: "POST", body: { repository } })
      madeNow.current = true
      setKey(made)
      setResult(null)
      onProgress?.()
    })
  const check = () =>
    run(async () => {
      const answer = await api<RepositoryCheck>("/repositories/check", { method: "POST", body: { repository } })
      setKey(answer.key)
      setResult(found(answer))
      if (answer.readable) onProgress?.()
    })
  const acceptHost = () =>
    run(async () => {
      const fingerprint = key?.offered_host_fingerprint ?? ""
      setKey(await api<RepositoryKey>("/repositories/host", { method: "POST", body: { repository, fingerprint } }))
      setResult(null)
      onProgress?.()
      toast("This is the Git host from now on. Check access again.")
    })
  const remove = () =>
    run(async () => {
      await api(`/repositories/key?${new URLSearchParams({ repository })}`, { method: "DELETE" })
      setKey((now) => now && { ...now, in_use: null, waiting: null, host_fingerprint: "", offered_host_fingerprint: "" })
      setResult(null)
      toast("The key is removed. Remove it at the Git host too.")
    })

  if (!key) return null
  const host = hostOf(key.add_url)
  const has = key.in_use ?? key.waiting
  return (
    <section aria-labelledby="repository-key" className={cn(!inForm && "mt-8 border-t border-border pt-6")}>
      <h3 id="repository-key" className="font-semibold">Private repository</h3>
      {!key.repository ? (
        <p className="mt-1 text-muted-foreground">
          A private repository on this Git host is read over SSH. Enter its SSH address, such as git@git.example.com:acme/shop.git.
        </p>
      ) : !has ? (
        <p className="mt-1 text-muted-foreground">
          {!inForm && "This repository has no deploy key. A private repository needs one. "}
          A deploy key lets the panel read this repository and nothing else.
        </p>
      ) : key.in_use ? (
        <p className="mt-1 text-muted-foreground">
          Deploy key made on {day.format(new Date(key.in_use.made_at))}:{" "}
          <code className="font-mono text-[12px] wrap-anywhere text-foreground">{key.in_use.fingerprint}</code>
        </p>
      ) : null}
      {key.waiting && (
        <div ref={newKey} role="group" aria-label="New deploy key" tabIndex={-1} className="mt-3 max-w-[640px] outline-none">
          <p>
            Add this key to the repository as a deploy key, then check access.
            {key.in_use && " It takes the old one's place when a check passes with it."}
          </p>
          <div className="mt-2 flex items-start gap-2 rounded-lg border border-border px-3 py-2">
            <code className="min-w-0 flex-1 font-mono text-[12px] wrap-anywhere">{key.waiting.public_key}</code>
            <CopyButton text={key.waiting.public_key} what="deploy key" />
          </div>
          <p className="mt-2 text-[13px] text-muted-foreground">
            {host ? (
              <a href={key.add_url} target="_blank" rel="noreferrer" className="text-foreground underline underline-offset-2">
                Add deploy key on {host}
              </a>
            ) : (
              "In the repository's settings at your Git host, add it as a deploy key."
            )}
            {host === "GitHub"
              ? " (Settings, Deploy keys). Leave “Allow write access” off: the panel only reads."
              : " Give it read access only: the panel only reads."}
          </p>
        </div>
      )}
      {key.offered_host_fingerprint && (
        <div role="alert" className="mt-3 max-w-[640px] rounded-lg bg-status-err-soft px-3.5 py-2.5">
          <p className="font-medium">{"The Git host isn't the one it was."}</p>
          <dl className="mt-1.5 grid gap-1 text-[13px]">
            <div><dt className="inline text-muted-foreground">It was </dt><dd className="inline font-mono text-[12px] wrap-anywhere">{key.host_fingerprint}</dd></div>
            <div><dt className="inline text-muted-foreground">It is now </dt><dd className="inline font-mono text-[12px] wrap-anywhere">{key.offered_host_fingerprint}</dd></div>
          </dl>
          <p className="mt-1.5 text-[13px] text-muted-foreground">
            Nothing is deployed from it until somebody says this is right. Compare the new fingerprint with what the host itself publishes, or ask whoever runs it.
          </p>
          {canChange && (
            <Button className="mt-2.5" onClick={() => setAsking("host")} disabled={busy}>This is the right host</Button>
          )}
        </div>
      )}
      {result && <p role="status" className={cn("mt-3", result.color)}>{result.text}</p>}
      {key.repository && (
        <div className="mt-4 flex flex-wrap gap-2.5">
          {!has && canChange && (
            <Button variant={inForm ? "primary" : "secondary"} onClick={make} disabled={busy}>Use a private repository</Button>
          )}
          {(has || !inForm) && (
            <Button variant={key.waiting ? "primary" : "secondary"} onClick={check} disabled={busy}>
              {busy ? "Working…" : "Check access"}
            </Button>
          )}
          {has && canChange && <Button onClick={make} disabled={busy}>Make a new key</Button>}
          {has && canChange && !inForm && (
            <Button variant="danger" onClick={() => setAsking("remove")} disabled={busy}>Remove the key</Button>
          )}
        </div>
      )}
      {!canChange && (
        <p className="mt-3 text-[13px] text-muted-foreground">Only team owners and admins can change this.</p>
      )}
      <ConfirmDialog
        open={asking === "host"}
        title="Is this the right Git host?"
        text={`From now on the panel takes ${key.offered_host_fingerprint} as this host. If somebody stands between the panel and the real host, they could read what is fetched.`}
        confirm="This is the right host"
        onConfirm={acceptHost}
        onClose={() => setAsking(null)}
      />
      <ConfirmDialog
        open={asking === "remove"}
        title="Remove the key?"
        text="Deployments of this repository fail from now on, unless anybody can read it. Remove the key at the Git host too."
        confirm="Remove the key"
        danger
        onConfirm={remove}
        onClose={() => setAsking(null)}
      />
    </section>
  )
}
