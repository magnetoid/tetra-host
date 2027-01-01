"use client"

import Link from "next/link"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import type { Bucket, Storage } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"

/** A project's buckets: delete one with its name typed, and take over the team's buckets of no project. */
export function Buckets({ project, initial, canChange }: { project: string; initial: Storage; canChange: boolean }) {
  const [{ buckets, unlinked, configured }, setData] = useState(initial)
  const [busy, setBusy] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<Bucket | null>(null)
  const [typed, setTyped] = useState("")
  const sending = useRef(false)
  const base = `/console/projects/${encodeURIComponent(project)}/storage`

  async function moveHere(bucket: Bucket) {
    if (busy) return
    setBusy(bucket.name)
    try {
      const moved = await api<Bucket>(`${base}/${encodeURIComponent(bucket.name)}/move`, { method: "POST" })
      setData((d) => ({ ...d, buckets: [...d.buckets, moved], unlinked: d.unlinked.filter((b) => b.name !== bucket.name) }))
      toast(`${bucket.label} is now in this project.`)
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy(null)
  }

  async function remove() {
    const bucket = deleting
    if (!bucket || typed !== bucket.label || sending.current) return
    sending.current = true
    setBusy(bucket.name)
    try {
      await api(`${base}/${encodeURIComponent(bucket.name)}?${new URLSearchParams({ confirm: typed })}`, { method: "DELETE" })
      setData((d) => ({ ...d, buckets: d.buckets.filter((b) => b.name !== bucket.name) }))
      setDeleting(null)
      toast(`${bucket.label} is deleted.`)
    } catch (error) {
      toast.error(reasonOf(error))
    }
    sending.current = false
    setBusy(null)
  }

  return (
    <section>
      <h2 id="storage-buckets" className="mb-1.5 text-base font-semibold">File storage</h2>
      <p className="mb-[18px] max-w-[560px] text-muted-foreground">
        {configured
          ? "Buckets keep uploads and large files. Apps reach them with any S3 library, at the address shown under each."
          : "File storage isn't set up on this platform yet. Buckets made before still work."}
      </p>

      {buckets.length === 0 ? (
        <p className="text-muted-foreground">No buckets in this project yet.</p>
      ) : (
        <ul aria-labelledby="storage-buckets" className="border-t border-border">
          {buckets.map((bucket) => (
            <li key={bucket.name} className="flex flex-col gap-2 border-b border-border py-3 sm:flex-row sm:items-start sm:gap-3">
              <div className="min-w-0 flex-1">
                <div className="font-medium wrap-anywhere">{bucket.label}</div>
                <div className="text-[13px] text-muted-foreground wrap-anywhere">{bucket.name}</div>
                {bucket.endpoint && <div className="text-[13px] text-muted-foreground wrap-anywhere">{bucket.endpoint}</div>}
              </div>
              {canChange && (
                <Button variant="danger" disabled={busy === bucket.name} onClick={() => { setTyped(""); setDeleting(bucket) }}>
                  Delete
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}

      {canChange && configured && (
        <Button asChild className="mt-4">
          <Link href={`/new/storage?${new URLSearchParams({ project })}`}>New bucket</Link>
        </Button>
      )}

      {unlinked.length > 0 && (
        <section aria-labelledby="storage-unlinked" className="mt-8">
          <h3 id="storage-unlinked" className="font-semibold">Buckets in no project</h3>
          <p className="mt-1 mb-3 text-muted-foreground">The team made these before buckets belonged to projects.</p>
          <ul className="border-t border-border">
            {unlinked.map((bucket) => (
              <li key={bucket.name} className="flex flex-wrap items-center gap-3 border-b border-border py-3">
                <div className="mr-auto min-w-0">
                  <div className="font-medium wrap-anywhere">{bucket.label}</div>
                  <div className="text-[13px] text-muted-foreground wrap-anywhere">{bucket.name}</div>
                </div>
                {canChange && <Button disabled={busy === bucket.name} onClick={() => moveHere(bucket)}>Move here</Button>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <ConfirmDialog
        open={deleting !== null}
        title={`Delete ${deleting?.label ?? ""}?`}
        text="Its files are deleted with it. This can't be undone."
        confirm="Delete bucket"
        danger
        disabled={typed !== deleting?.label || busy !== null}
        onConfirm={remove}
        onClose={() => setDeleting(null)}
      >
        <Field label={<>Type {deleting?.label} to confirm</>} className="mt-4 wrap-anywhere">
          <Input
            value={typed}
            autoComplete="off"
            onChange={(event) => setTyped(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && void remove()}
          />
        </Field>
      </ConfirmDialog>
    </section>
  )
}
