"use client"

import { useId, useRef, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { Loading, Skeleton } from "@/components/ui/skeleton"
import type { CronJob, CronJobs as Jobs, CronRun } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { cronWords } from "@/lib/cron-words"
import { formatDayTime } from "@/lib/format"

const METHODS: CronJob["method"][] = ["GET", "POST", "HEAD"]

/** A project's cron jobs: add, change, pause, remove, see their runs, and take over the team's jobs of no project. */
export function CronJobs({ project, initial }: { project: string; initial: Jobs }) {
  const [{ jobs, unlinked }, setData] = useState(initial)
  const [busy, setBusy] = useState<string | null>(null)
  const [editing, setEditing] = useState<string | null>(null)
  const [removing, setRemoving] = useState<CronJob | null>(null)
  const base = `/console/projects/${encodeURIComponent(project)}/cron-jobs`

  const replace = (changed: CronJob) => setData((d) => ({ ...d, jobs: d.jobs.map((j) => (j.id === changed.id ? changed : j)) }))

  async function run(id: string, work: () => Promise<void>) {
    if (busy) return
    setBusy(id)
    try {
      await work()
    } catch (error) {
      toast.error(reasonOf(error))
    }
    setBusy(null)
  }

  const pause = (job: CronJob) =>
    run(job.id, async () => {
      replace(await api<CronJob>(`${base}/${encodeURIComponent(job.id)}`, { method: "PATCH", body: { enabled: !job.enabled } }))
      toast(job.enabled ? `${job.name} is paused.` : `${job.name} runs again.`)
    })

  const moveHere = (job: CronJob) =>
    run(job.id, async () => {
      const moved = await api<CronJob>(`${base}/${encodeURIComponent(job.id)}/move`, { method: "POST" })
      setData((d) => ({ jobs: [...d.jobs, moved], unlinked: d.unlinked.filter((j) => j.id !== job.id) }))
      toast(`${job.name} is now in this project.`)
    })

  const remove = (job: CronJob) =>
    run(job.id, async () => {
      setRemoving(null)
      await api(`${base}/${encodeURIComponent(job.id)}`, { method: "DELETE" })
      setData((d) => ({ ...d, jobs: d.jobs.filter((j) => j.id !== job.id) }))
      toast(`${job.name} is removed.`)
    })

  return (
    <section>
      <h2 id="cron-jobs" className="mb-1.5 text-base font-semibold">Cron jobs</h2>
      <p className="mb-[18px] max-w-[560px] text-muted-foreground">
        A cron job opens an address of your app on a schedule, such as every night. Times are in UTC.
      </p>

      {jobs.length === 0 ? (
        <p className="text-muted-foreground">No cron jobs in this project yet.</p>
      ) : (
        <ul aria-labelledby="cron-jobs" className="max-w-[720px] border-t border-border">
          {jobs.map((job) => (
            <li key={job.id} className="border-b border-border py-3">
              <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:gap-3">
                <div className="min-w-0 flex-1">
                  <div className="font-medium wrap-anywhere">{job.name}</div>
                  <div className="text-[13px] text-muted-foreground">{scheduleOf(job.schedule)}</div>
                  <div className="text-[13px] text-muted-foreground wrap-anywhere">{job.method} {job.url}</div>
                  <div className={`text-[13px] ${job.lastRun && !job.ok ? "text-status-err" : "text-muted-foreground"}`}>{lastRunOf(job)}</div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button aria-expanded={editing === job.id} onClick={() => setEditing(editing === job.id ? null : job.id)}>Edit</Button>
                  <Button disabled={busy === job.id} onClick={() => pause(job)}>{job.enabled ? "Pause" : "Resume"}</Button>
                  <Button variant="danger" disabled={busy === job.id} onClick={() => setRemoving(job)}>Remove</Button>
                </div>
              </div>
              {editing === job.id && (
                <JobForm
                  job={job}
                  onSend={async (body) => {
                    replace(await api<CronJob>(`${base}/${encodeURIComponent(job.id)}`, { method: "PATCH", body }))
                    setEditing(null)
                    toast(`${job.name} is saved.`)
                  }}
                  onClose={() => setEditing(null)}
                />
              )}
              <Runs path={`${base}/${encodeURIComponent(job.id)}/runs`} />
            </li>
          ))}
        </ul>
      )}

      <section aria-labelledby="cron-add" className="mt-6 max-w-[560px]">
        <h3 id="cron-add" className="mb-3 font-semibold">Add a cron job</h3>
        <JobForm
          onSend={async (body) => {
            const added = await api<CronJob>(base, { method: "POST", body })
            setData((d) => ({ ...d, jobs: [...d.jobs, added] }))
          }}
        />
      </section>

      {unlinked.length > 0 && (
        <section aria-labelledby="cron-unlinked" className="mt-8 max-w-[720px]">
          <h3 id="cron-unlinked" className="font-semibold">Cron jobs in no project</h3>
          <p className="mt-1 mb-3 text-muted-foreground">The team made these before cron jobs belonged to projects.</p>
          <ul className="border-t border-border">
            {unlinked.map((job) => (
              <li key={job.id} className="flex flex-wrap items-center gap-3 border-b border-border py-3">
                <div className="mr-auto min-w-0">
                  <div className="font-medium wrap-anywhere">{job.name}</div>
                  <div className="text-[13px] text-muted-foreground wrap-anywhere">{scheduleOf(job.schedule)}, {job.method} {job.url}</div>
                </div>
                <Button disabled={busy === job.id} onClick={() => moveHere(job)}>Move here</Button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <ConfirmDialog
        open={removing !== null}
        title={`Remove ${removing?.name ?? ""}?`}
        text="It stops running, and its runs are forgotten."
        confirm="Remove cron job"
        danger
        onConfirm={() => removing && remove(removing)}
        onClose={() => setRemoving(null)}
      />
    </section>
  )
}

type JobBody = { name?: string; schedule: string; url: string; method: CronJob["method"] }

/** Adds a job, or with `job` changes its schedule and address. Its name stays. */
function JobForm({ job, onSend, onClose }: { job?: CronJob; onSend: (body: JobBody) => Promise<void>; onClose?: () => void }) {
  const id = useId()
  const sending = useRef(false)
  const [name, setName] = useState("")
  const [schedule, setSchedule] = useState(job?.schedule ?? "")
  const [url, setUrl] = useState(job?.url ?? "")
  const [method, setMethod] = useState<CronJob["method"]>(job?.method ?? "GET")
  const [problem, setProblem] = useState<string | null>(null)
  const words = cronWords(schedule)

  async function send(event: FormEvent) {
    event.preventDefault()
    if (sending.current) return
    if (!job && !name.trim()) return setProblem("Give the job a name.")
    if (schedule.trim().split(/\s+/).length !== 5) return setProblem("Write the schedule as five parts: minute, hour, day, month and weekday.")
    if (!/^https?:\/\/\S+/.test(url.trim())) return setProblem("Enter the address, starting with https:// or http://.")
    sending.current = true
    setProblem(null)
    try {
      await onSend({ ...(job ? {} : { name: name.trim() }), schedule: schedule.trim(), url: url.trim(), method })
      if (!job) {
        setName("")
        setSchedule("")
        setUrl("")
        setMethod("GET")
      }
    } catch (error) {
      setProblem(reasonOf(error))
    }
    sending.current = false
  }

  return (
    <form noValidate onSubmit={send} className={`grid max-w-[560px] gap-[18px] ${job ? "mt-4" : ""}`}>
      {!job && (
        <div className="grid gap-1.5">
          <label htmlFor={`${id}-name`} className="font-medium">Name</label>
          <Input id={`${id}-name`} value={name} autoComplete="off" placeholder="Send reminders" onChange={(event) => setName(event.target.value)} />
        </div>
      )}
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-schedule`} className="font-medium">Schedule</label>
        <Input id={`${id}-schedule`} value={schedule} autoComplete="off" spellCheck={false} placeholder="0 3 * * *"
          className="font-mono" aria-describedby={`${id}-schedule-help`} onChange={(event) => setSchedule(event.target.value)} />
        <p id={`${id}-schedule-help`} aria-live="polite" className="text-[13px] text-muted-foreground">
          {words ?? "Five parts: minute, hour, day, month and weekday. 0 3 * * * is every day at 03:00."}
        </p>
      </div>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}-url`} className="font-medium">Address to open</label>
        <div className="flex gap-2">
          <Select aria-label="Method" value={method} onChange={(event) => setMethod(event.target.value as CronJob["method"])}>
            {METHODS.map((m) => <option key={m} value={m}>{m}</option>)}
          </Select>
          <Input id={`${id}-url`} value={url} inputMode="url" autoComplete="off" autoCapitalize="none" spellCheck={false}
            placeholder="https://www.example.com/tasks/nightly" onChange={(event) => setUrl(event.target.value)} />
        </div>
      </div>
      {problem && <p role="alert" className="wrap-anywhere text-status-err">{problem}</p>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary">{job ? "Save" : "Add cron job"}</Button>
        {onClose && <Button onClick={onClose}>Cancel</Button>}
      </div>
    </form>
  )
}

/** The last runs, read when opened. */
function Runs({ path }: { path: string }) {
  const [runs, setRuns] = useState<CronRun[] | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  async function load(open: boolean) {
    if (!open || runs) return
    try {
      setRuns(await api<CronRun[]>(path))
    } catch (error) {
      setProblem(reasonOf(error))
    }
  }

  return (
    <details className="mt-2 text-[13px]" onToggle={(event) => void load(event.currentTarget.open)}>
      <summary className="cursor-pointer text-link">Last runs</summary>
      {problem ? (
        <p className="mt-2 text-status-err">{problem}</p>
      ) : runs === null ? (
        <Loading className="mt-2"><Skeleton className="w-56" /><Skeleton className="w-44" /></Loading>
      ) : runs.length === 0 ? (
        <p className="mt-2 text-muted-foreground">It hasn't run yet.</p>
      ) : (
        <ul className="mt-2 grid gap-1">
          {runs.map((r) => (
            <li key={r.at} className={r.ok ? "text-muted-foreground" : "text-status-err"}>
              {formatDayTime(r.at)}: {r.ok ? "worked" : "failed"}{r.detail ? `, ${r.detail}` : ""}, {r.durationMs} ms
            </li>
          ))}
        </ul>
      )}
    </details>
  )
}

function scheduleOf(schedule: string): string {
  const words = cronWords(schedule)
  return words ? `${words} (${schedule})` : schedule
}

function lastRunOf(job: CronJob): string {
  if (!job.enabled) return "Paused"
  if (!job.lastRun) return "Hasn't run yet"
  return `Last run ${job.ok ? "worked" : `failed${job.detail ? `: ${job.detail}` : ""}`}, ${formatDayTime(job.lastRun)}`
}
