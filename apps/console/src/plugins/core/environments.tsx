"use client"

import { useRouter } from "next/navigation"
import { useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import type { Environment } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { projectLink } from "@/lib/project-link"

const KIND: Record<Environment["kind"], string> = {
  production: "Production",
  staging: "Staging",
  preview: "Preview of a branch",
}

/** The project's environments: add a staging one, delete an empty one or a preview. */
export function Environments({
  slug,
  current,
  environments,
  canChange,
}: {
  slug: string
  /** The one open now: deleting it goes back to production. */
  current: string
  environments: Environment[]
  canChange: boolean
}) {
  const router = useRouter()
  const [name, setName] = useState("")
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState<Environment | null>(null)
  const [problem, setProblem] = useState("")
  const base = `/console/projects/${encodeURIComponent(slug)}/environments`

  async function add(event: FormEvent) {
    event.preventDefault()
    if (!name.trim() || busy) return
    setBusy(true)
    setProblem("")
    try {
      const made = await api<Environment>(base, { method: "POST", body: { name: name.trim() } })
      toast(`${made.name} is added. Add an app there, or move one, to use it.`)
      router.push(projectLink(slug, "overview", { env: made.slug }))
    } catch (error) {
      setProblem(reasonOf(error))
      setBusy(false)
    }
  }

  async function remove(env: Environment) {
    setAsking(null)
    setBusy(true)
    setProblem("")
    try {
      await api(`${base}/${encodeURIComponent(env.slug)}`, { method: "DELETE" })
      toast(`${env.name} is deleted.`)
      if (env.slug === current) router.push(projectLink(slug, "settings/general"))
      else router.refresh()
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  const preview = asking?.kind === "preview"
  return (
    <section aria-labelledby="environments" className="mt-8 max-w-[560px] border-t border-border pt-5">
      <h2 id="environments" className="text-base font-semibold">Environments</h2>
      <p className="mt-1 text-muted-foreground">
        Each one runs its own copy of the apps, with its own variables and address.
      </p>
      <ul className="mt-3 divide-y divide-border rounded-lg border border-border">
        {environments.map((env) => (
          <li key={env.slug} className="flex min-h-12 items-center gap-3 px-3.5 py-2">
            <div className="min-w-0 flex-1">
              <span data-name className="block truncate font-medium">{env.name}</span>
              <span className="text-[13px] text-muted-foreground">{KIND[env.kind]}</span>
            </div>
            {canChange && env.kind !== "production" && (
              <Button
                variant="link"
                aria-label={`Delete ${env.name}`}
                disabled={busy}
                onClick={() => setAsking(env)}
              >
                Delete
              </Button>
            )}
          </li>
        ))}
      </ul>
      <Problem className="mt-2">{problem}</Problem>
      {canChange && (
        <form onSubmit={add} className="mt-4 flex flex-wrap items-end gap-2.5">
          <Field label="New environment" className="flex-1">
            <Input value={name} onChange={(event) => setName(event.target.value)} placeholder="Staging" maxLength={120} />
          </Field>
          <Button type="submit" disabled={busy || !name.trim()}>Add environment</Button>
        </form>
      )}
      <ConfirmDialog
        open={asking !== null}
        title={preview ? `Delete the preview ${asking?.name}?` : `Delete ${asking?.name}?`}
        text={
          preview
            ? "Its app stops and is removed, with its data. A new push to the branch makes it again."
            : "Only an empty environment can go. This can't be undone."
        }
        confirm={preview ? "Delete preview" : "Delete environment"}
        danger
        onConfirm={() => asking && remove(asking)}
        onClose={() => setAsking(null)}
      />
    </section>
  )
}
