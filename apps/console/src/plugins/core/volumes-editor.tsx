"use client"

import { useRouter } from "next/navigation"
import { useId, useRef, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { DeployButton } from "@/components/project/deploy-button"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import type { KeptFolder, Volumes } from "@/contract/volumes"
import { api, reasonOf } from "@/lib/api-client"

type Asked = { what: "move" | "detach" | "delete"; volume: KeptFolder }

/** Whether the next deploy changes something about it. Unknown counts as no. */
const waits = ({ attached, inUse }: KeptFolder) => inUse !== null && attached !== inUse

function stateOf({ attached, inUse }: KeptFolder): string {
  if (!attached) return "Not used by the app"
  if (inUse === null) return "The server didn't say whether it is in use"
  return inUse ? "In use" : "From the next deploy"
}

/** The folders that an app from Git keeps. A change is saved at once and applies at the next deploy. */
export function VolumesEditor({ project, env, seen }: { project: string; env: string; seen: Volumes }) {
  const router = useRouter()
  const id = useId()
  const sending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState("")
  const [path, setPath] = useState("")
  const [problem, setProblem] = useState("")
  const [asked, setAsked] = useState<Asked | null>(null)
  const { app, canChange, preview, volumes } = seen
  const address = `/apps/${encodeURIComponent(seen.project ?? "")}/volumes`

  /** What went wrong, or nothing. A second click while one is on its way does nothing. */
  async function send(to: string, init: { method: "POST" | "PATCH" | "DELETE"; body?: object }): Promise<string | null> {
    if (sending.current) return null
    sending.current = true
    setBusy(true)
    try {
      await api(`${address}${to}`, init)
      router.refresh()
      return ""
    } catch (error) {
      return reasonOf(error)
    } finally {
      sending.current = false
      setBusy(false)
    }
  }
  const of = (volume: KeptFolder) => `/${encodeURIComponent(volume.name)}`

  async function add(event: FormEvent) {
    event.preventDefault()
    if (!name || !path) return
    setProblem("")
    const refused = await send("", { method: "POST", body: { name, path } })
    if (refused === "") {
      setName("")
      setPath("")
    } else if (refused) setProblem(refused)
  }

  async function change(volume: KeptFolder, attached: boolean) {
    const refused = await send(of(volume), { method: "PATCH", body: { attached } })
    if (refused) toast.error(refused)
    setAsked(null)
  }

  async function remove(volume: KeptFolder) {
    const refused = await send(`${of(volume)}?${new URLSearchParams({ confirm: volume.name })}`, { method: "DELETE" })
    if (refused) toast.error(refused)
    else if (refused === "") toast(`${volume.name} and its files are deleted.`)
    setAsked(null)
  }

  return (
    <>
      <p className="mb-4 text-muted-foreground">
        {preview
          ? "A preview gets the volumes of its app, empty. They go when the preview does."
          : "Files in these folders stay when the app is deployed again. Everything else that it writes is lost."}
      </p>
      {volumes.length === 0 ? (
        !preview && <p className="mb-4">{`${app} keeps no folder yet.`}</p>
      ) : (
        <ul className="mb-4 divide-y divide-border rounded-lg border border-border">
          {volumes.map((volume) => (
            <li key={volume.name} aria-label={volume.name} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-3.5 py-3">
              <div className="min-w-0 grow basis-56">
                <p className="flex flex-wrap items-baseline gap-x-2.5 wrap-anywhere">
                  <span className="font-medium">{volume.name}</span>
                  <span className="font-mono text-[12px]">{volume.path}</span>
                </p>
                <p className="text-[13px] text-muted-foreground">
                  <span>{stateOf(volume)}</span>
                  {!volume.attached && volume.inUse && <span>. The running version has it until the next deploy.</span>}
                </p>
              </div>
              {canChange && (
                <div className="flex flex-wrap gap-2">
                  {volume.attached ? (
                    <>
                      <Button aria-label={`Change the folder of ${volume.name}`} disabled={busy} onClick={() => setAsked({ what: "move", volume })}>
                        Change folder
                      </Button>
                      <Button aria-label={`Detach ${volume.name}`} disabled={busy} onClick={() => setAsked({ what: "detach", volume })}>
                        Detach
                      </Button>
                    </>
                  ) : (
                    <>
                      <Button aria-label={`Attach ${volume.name} again`} disabled={busy} onClick={() => change(volume, true)}>
                        Attach again
                      </Button>
                      <Button variant="danger" aria-label={`Delete the files of ${volume.name}`} disabled={busy} onClick={() => setAsked({ what: "delete", volume })}>
                        Delete its files
                      </Button>
                    </>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {canChange && volumes.some(waits) && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-muted px-3.5 py-3">
          <p>The change applies at the next deploy.</p>
          <DeployButton project={project} env={env} app={app ?? ""} label="Deploy now" />
        </div>
      )}
      {canChange ? (
        <form noValidate onSubmit={add} className="mt-6 grid gap-3">
          <h3 className="font-medium">Add a volume</h3>
          <div className="flex flex-wrap items-end gap-3">
            <div className="grid min-w-0 basis-40 gap-1.5">
              <label htmlFor={`${id}-name`}>Name</label>
              <Input
                id={`${id}-name`} value={name} placeholder="uploads" autoComplete="off" autoCapitalize="none" spellCheck={false}
                aria-invalid={problem !== ""} aria-describedby={problem ? `${id}-problem` : undefined}
                onChange={(event) => setName(event.target.value)}
              />
            </div>
            <div className="grid min-w-0 grow basis-56 gap-1.5">
              <label htmlFor={`${id}-path`}>Folder in the app</label>
              <Input
                id={`${id}-path`} value={path} placeholder="/app/uploads" autoComplete="off" autoCapitalize="none" spellCheck={false}
                aria-invalid={problem !== ""} aria-describedby={problem ? `${id}-problem` : undefined}
                onChange={(event) => setPath(event.target.value)}
              />
            </div>
            <Button type="submit" disabled={busy || !name || !path}>Add volume</Button>
          </div>
          {problem && <p role="alert" id={`${id}-problem`} className="text-[13px] text-status-err">{problem}</p>}
          <p className="text-[13px] text-muted-foreground">
            Files that are in the folder now come along at the next deploy. The app is stopped while they are copied.
          </p>
        </form>
      ) : (
        !preview && <p className="text-muted-foreground">Only team owners and admins can change this.</p>
      )}
      {asked?.what === "move" && (
        <MoveVolume
          volume={asked.volume} busy={busy} onClose={() => setAsked(null)}
          onMove={(to) => send(of(asked.volume), { method: "PATCH", body: { path: to } })}
        />
      )}
      {asked?.what === "detach" && (
        <ConfirmDialog
          open title={`Detach ${asked.volume.name}?`} confirm="Detach" disabled={busy}
          text={`${app} doesn't have it from the next deploy on. Its files stay. It isn't backed up any more; its newest backup stays while the app exists.`}
          onConfirm={() => change(asked.volume, false)} onClose={() => setAsked(null)}
        />
      )}
      {asked?.what === "delete" && (
        <DeleteFiles volume={asked.volume} busy={busy} onDelete={() => remove(asked.volume)} onClose={() => setAsked(null)} />
      )}
    </>
  )
}

function MoveVolume({ volume, busy, onMove, onClose }: {
  volume: KeptFolder
  busy: boolean
  onMove: (path: string) => Promise<string | null>
  onClose: () => void
}) {
  const id = useId()
  const [path, setPath] = useState(volume.path)
  const [problem, setProblem] = useState("")

  async function move() {
    if (!path) return
    setProblem("")
    const refused = await onMove(path)
    if (refused === "") onClose()
    else if (refused) setProblem(refused)
  }

  return (
    <ConfirmDialog
      open title={`Change the folder of ${volume.name}`} confirm="Change folder" disabled={busy || !path}
      text="From the next deploy its files are in the new folder. What the app has in that folder now is hidden by them."
      onConfirm={move} onClose={onClose}
    >
      <label className="mt-4 grid gap-1.5">
        Folder in the app
        <Input
          value={path} autoComplete="off" autoCapitalize="none" spellCheck={false}
          aria-invalid={problem !== ""} aria-describedby={problem ? `${id}-problem` : undefined}
          onChange={(event) => setPath(event.target.value)} onKeyDown={(event) => event.key === "Enter" && void move()}
        />
      </label>
      {problem && <p role="alert" id={`${id}-problem`} className="mt-1.5 text-[13px] text-status-err">{problem}</p>}
    </ConfirmDialog>
  )
}

function DeleteFiles({ volume, busy, onDelete, onClose }: {
  volume: KeptFolder
  busy: boolean
  onDelete: () => void
  onClose: () => void
}) {
  const [typed, setTyped] = useState("")
  return (
    <ConfirmDialog
      open danger title={`Delete the files of ${volume.name}?`} confirm="Delete its files" disabled={busy || typed !== volume.name}
      text={`${volume.name} and everything in it is deleted. This can't be undone.`}
      onConfirm={onDelete} onClose={onClose}
    >
      <label className="mt-4 grid gap-1.5 wrap-anywhere">
        Type {volume.name} to confirm
        <Input value={typed} autoComplete="off" onChange={(event) => setTyped(event.target.value)} />
      </label>
    </ConfirmDialog>
  )
}
