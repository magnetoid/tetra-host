"use client"

import { useEffect, useState } from "react"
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
  onReadable?: () => void
  /** Under the fields of a form that is still being filled in, not on a page of its own. */
  inForm?: boolean
}

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })
const hostOf = (addUrl: string) =>
  addUrl.includes("github.com") ? "GitHub" : addUrl.includes("gitlab.com") ? "GitLab" : addUrl ? "Bitbucket" : ""

/** The deploy key with which the panel reads a private repository: made here, pasted at the Git host, then checked. */
export function RepositoryKeyPart({ repository, canChange, start, onReadable, inForm = false }: Props) {
  const [key, setKey] = useState<RepositoryKey | null>(start ?? null)
  const [busy, setBusy] = useState(false)
  const [found, setFound] = useState<{ ok: boolean; text: string } | null>(null)
  const [asking, setAsking] = useState<"host" | "remove" | null>(null)

  useEffect(() => {
    if (start || !repository) return
    let wanted = true
    api<RepositoryKey>(`/repositories/key?${new URLSearchParams({ repository })}`)
      .then((answer) => wanted && setKey(answer))
      // Without it, the rest of the page still works.
      .catch(() => {})
    return () => {
      wanted = false
    }
  }, [repository, start])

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
      setKey(await api<RepositoryKey>("/repositories/key", { method: "POST", body: { repository } }))
      setFound(null)
    })
  const check = () =>
    run(async () => {
      const answer = await api<RepositoryCheck>("/repositories/check", { method: "POST", body: { repository } })
      setKey(answer.key)
      setFound({ ok: answer.readable, text: answer.message })
      if (answer.readable) onReadable?.()
    })
  const acceptHost = () =>
    run(async () => {
      const fingerprint = key?.offered_host_fingerprint ?? ""
      setKey(await api<RepositoryKey>("/repositories/host", { method: "POST", body: { repository, fingerprint } }))
      setFound(null)
      toast("This is the Git host from now on. Check access again.")
    })
  const remove = () =>
    run(async () => {
      await api(`/repositories/key?${new URLSearchParams({ repository })}`, { method: "DELETE" })
      setKey((now) => now && { ...now, in_use: null, waiting: null, host_fingerprint: "", offered_host_fingerprint: "" })
      setFound(null)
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
          The panel reads this repository as anybody can. A private one needs a deploy key, which lets the panel read this repository and nothing else.
        </p>
      ) : key.in_use ? (
        <p className="mt-1 text-muted-foreground">
          The panel reads it with a deploy key made on {day.format(new Date(key.in_use.made_at))}:{" "}
          <code className="font-mono text-[12px] wrap-anywhere text-foreground">{key.in_use.fingerprint}</code>
        </p>
      ) : null}
      {key.waiting && (
        <div className="mt-3 max-w-[640px]">
          <p>
            Add this key to the repository as a deploy key, then check access.
            {key.in_use && " The old key works until a check passes with the new one."}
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
      {found && (
        <p role="status" className={cn("mt-3", found.ok ? "text-status-ok" : "text-status-err")}>{found.text}</p>
      )}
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
