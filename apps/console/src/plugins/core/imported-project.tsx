"use client"

import { useId, useState } from "react"
import { useRouter } from "next/navigation"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import type { ImportDetail, ImportSummary } from "@/contract/imports"
import { api, reasonOf } from "@/lib/api-client"

function canRestart(run: ImportDetail, id: string, service: string) {
  // Only the detail endpoint can advertise controls for an isolated trial.
  return run.id === id && run.state === "staged" && run.services.includes(service) &&
    !!run.controls && Object.hasOwn(run.controls, service) && Array.isArray(run.controls[service]) && run.controls[service].includes("restart")
}

export function ImportedProject({ run, columns }: { run: ImportSummary; columns: string }) {
  const router = useRouter()
  const panel = useId()
  const [open, setOpen] = useState(false)
  const [detail, setDetail] = useState<ImportDetail>()
  const [busy, setBusy] = useState(false)
  const [serviceToRestart, setServiceToRestart] = useState<string>()
  const [problem, setProblem] = useState("")
  const encoded = encodeURIComponent(run.id)
  const read = () => api<ImportDetail>(`/console/imports/${encoded}`, { cache: "no-store" })

  async function update(service?: string) {
    if (busy || (service !== undefined && (service !== serviceToRestart || !detail || !canRestart(detail, run.id, service)))) return
    setServiceToRestart(undefined)
    setBusy(true)
    setProblem("")
    try {
      if (service !== undefined) {
        const latest = await read()
        if (!canRestart(latest, run.id, service)) {
          setDetail(latest)
          setProblem("Trial service restart is no longer available.")
          return
        }
        try {
          await api(`/console/imports/${encoded}/services/${encodeURIComponent(service)}/restart`, { method: "POST" })
        } catch (error) {
          setProblem(reasonOf(error))
        } finally {
          router.refresh()
        }
      }
      setDetail(await read())
    } catch (error) {
      setDetail(undefined)
      setProblem((previous) => [previous, `Import details could not be refreshed. ${reasonOf(error)}`].filter(Boolean).join(" "))
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className="border-b border-border">
      <button
        type="button"
        className={`grid w-full cursor-pointer grid-cols-[minmax(0,1fr)] items-center gap-2.5 px-2 py-[18px] text-left hover:bg-sidebar ${columns}`}
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => {
          setOpen(!open)
          if (!open) void update()
        }}
      >
        <span className="truncate text-[15px] font-semibold">{run.project}</span>
        <span className="text-[13px] text-muted-foreground">Import run · {run.id}</span>
        <span className="text-[13px] text-muted-foreground">{detail?.state ?? run.state}</span>
      </button>
      <section id={panel} hidden={!open} aria-label={`Import details for ${run.project}, run ${run.id}`} className="space-y-4 border-t border-border bg-sidebar p-4">
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => void update()} disabled={busy}>Refresh details</Button>
          {busy && <span className="text-muted-foreground" role="status">Checking import…</span>}
        </div>
        {problem && <p role="alert" className="text-status-err">{problem}</p>}
        {detail && (
          <>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <h2 className="font-semibold">Services</h2>
                {detail.services.length ? (
                  <dl className="text-sm">
                    {detail.services.map((name) => (
                      <div key={name} className="flex flex-wrap gap-x-2 wrap-anywhere">
                        <dt>{name}</dt>
                        <dd className="text-muted-foreground">
                          {detail.service_states && Object.hasOwn(detail.service_states, name) ? detail.service_states[name] : "Status unavailable"}
                        </dd>
                        {canRestart(detail, run.id, name) && (
                          <dd><Button variant="secondary" disabled={busy} onClick={() => setServiceToRestart(name)}>Restart {name}</Button></dd>
                        )}
                      </div>
                    ))}
                  </dl>
                ) : <p className="text-muted-foreground">No services reported.</p>}
              </div>
              <div>
                <h2 className="font-semibold">Volumes</h2>
                {detail.volumes.length ? (
                  <ul className="text-sm wrap-anywhere">{detail.volumes.map((name) => <li key={name}>{name}</li>)}</ul>
                ) : <p className="text-muted-foreground">No volumes reported.</p>}
              </div>
            </div>
            <div>
              <h2 className="font-semibold">Import event log</h2>
              {detail.log ? (
                <pre className="mt-2 max-h-64 overflow-auto rounded-md border border-border bg-background p-3 text-xs wrap-anywhere whitespace-pre-wrap">{detail.log}</pre>
              ) : <p className="text-muted-foreground">No events reported.</p>}
            </div>
          </>
        )}
      </section>
      <ConfirmDialog
        open={serviceToRestart !== undefined}
        title={`Restart ${serviceToRestart} in trial ${run.id}?`}
        text="This restarts only the selected service in the isolated trial. It does not restart any live services."
        confirm="Confirm restart"
        onClose={() => setServiceToRestart(undefined)}
        onConfirm={() => {
          if (serviceToRestart !== undefined) void update(serviceToRestart)
        }}
      />
    </li>
  )
}
