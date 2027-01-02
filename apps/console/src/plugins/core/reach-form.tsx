"use client"

import { useState } from "react"

import { Alert, Problem } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Checkbox, Radio, RadioGroup } from "@/components/ui/choice"
import { Dialog } from "@/components/ui/dialog"
import { Cell, Row, Table } from "@/components/ui/table"
import type { ProjectToGive, Reach, ReachChanged, TeamMember } from "@/contract/team"
import { api, reasonOf } from "@/lib/api-client"

type Given = { look: boolean; mail: boolean }
const NOTHING: Given = { look: false, mail: false }

/** An owner's choice while it is being made. What was ticked comes back when they change their mind about `everything`. */
export type ReachChoice = { everything: boolean; looksAfterMail: boolean; projects: Record<string, Given> }

export const choiceOf = (reach: Reach | null): ReachChoice => ({
  everything: reach?.everything ?? true,
  looksAfterMail: reach?.looks_after_mail ?? false,
  projects: Object.fromEntries((reach?.projects ?? []).map(({ project, look, mail }) => [project, { look, mail }])),
})

/** What the backend is told. Without the mail of projects that have none any more, which it would refuse. */
export function toSend({ everything, looksAfterMail, projects }: ReachChoice, offered: ProjectToGive[]) {
  if (everything) return { everything, looks_after_mail: looksAfterMail, projects: [] }
  return {
    everything, looks_after_mail: false,
    projects: offered
      .map(({ project, mail: hasMail }) => {
        const { look, mail } = projects[project] ?? NOTHING
        return { project, look, mail: mail && hasMail.length > 0 }
      })
      .filter(({ look, mail }) => look || mail),
  }
}

/** "Harbor Cafe and its mail, Atlas Docs, mail of Field Notes". */
export function reachWords({ everything, looks_after_mail, projects }: Reach): string {
  if (everything) return looks_after_mail ? "Everything, also changes mail" : "Everything"
  if (projects.length === 0) return "No projects yet"
  const words = projects.map(({ name, look, mail }) => (look ? `${name}${mail ? " and its mail" : ""}` : `mail of ${name}`)).join(", ")
  return words[0].toUpperCase() + words.slice(1)
}

export function ReachFields({ legend, choice, onChange, projects }: {
  legend: string; choice: ReachChoice; onChange: (choice: ReachChoice) => void; projects: ProjectToGive[]
}) {
  const give = (project: string, change: Partial<Given>) =>
    onChange({ ...choice, projects: { ...choice.projects, [project]: { ...(choice.projects[project] ?? NOTHING), ...change } } })
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <RadioGroup
        legend={legend} value={choice.everything ? "everything" : "chosen"}
        onChange={(value) => onChange({ ...choice, everything: value === "everything" })}
      >
        <Radio value="everything" label="Everything in this account" about="They see all projects and deploy. New projects too." />
        <Radio value="chosen" label="Only what I choose" about="They don't see any other project, nor the rest of the account." />
      </RadioGroup>
      {choice.everything ? (
        <Checkbox
          label="Also changes mail" about="Mailboxes, forwarding and passwords, on every domain."
          checked={choice.looksAfterMail} onChange={(event) => onChange({ ...choice, looksAfterMail: event.target.checked })}
        />
      ) : projects.length === 0 ? (
        <p className="text-muted-foreground">There are no projects to choose from yet.</p>
      ) : (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-2.5">
          <Table label="Projects they can use" columns={["Project", "What they can do"]}>
            {projects.map(({ project, name, mail }) => {
              const given = choice.projects[project] ?? NOTHING
              const about = <span className="sr-only">{name}</span>
              return (
                <Row key={project}>
                  <Cell className="basis-full font-medium">{name}</Cell>
                  <Cell>
                    <div className="flex flex-wrap gap-x-5 gap-y-2">
                      <Checkbox label={<>Look at it {about}</>} checked={given.look} onChange={(event) => give(project, { look: event.target.checked })} />
                      {mail.length > 0 ? (
                        <Checkbox label={<>Look after its mail {about}</>} about={mail.join(", ")} checked={given.mail} onChange={(event) => give(project, { mail: event.target.checked })} />
                      ) : <span className="text-muted-foreground">No mail in this project</span>}
                    </div>
                  </Cell>
                </Row>
              )
            })}
          </Table>
          <p className="text-[13px] text-muted-foreground">
            Who looks at a project sees its apps, deployments, logs and numbers, and the names of its variables, and changes nothing.
            Who looks after its mail adds, changes and deletes mailboxes and forwarding.
          </p>
        </div>
      )}
    </div>
  )
}

/** The window where an owner changes what one member can reach. */
export function ChangeReach({ member, projects, onSaved, onClose }: {
  member: TeamMember; projects: ProjectToGive[]; onSaved: () => void; onClose: () => void
}) {
  const name = member.full_name || member.email
  const [choice, setChoice] = useState(choiceOf(member.reach))
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  const [changed, setChanged] = useState<ReachChanged | null>(null)

  async function save() {
    setBusy(true)
    setProblem("")
    try {
      const answer = await api<ReachChanged>(`/team/members/${member.id}/reach`, { method: "PUT", body: toSend(choice, projects) })
      onSaved()
      if ([answer.pushes_off, answer.pushes_unknown, answer.notices_off, answer.notices_unknown].some((found) => found.length)) setChanged(answer)
      else onClose()
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  if (changed) {
    return (
      <Dialog open size="middle" title="Saved. Look at what they had set up" onClose={onClose} footer={<Button variant="primary" onClick={onClose}>Done</Button>}>
        <div className="mt-4 grid gap-3">
          {changed.pushes_off.length > 0 && (
            <Alert tone="info" title={`Off now: ${changed.pushes_off.join(", ")}`}>
              {name} had set up that a push deploys these, and knows the secret. Turn it on again in the settings of each app, if you want it.
            </Alert>
          )}
          {changed.pushes_unknown.length > 0 && (
            <Alert tone="warn" title={`Still on: ${changed.pushes_unknown.join(", ")}`}>
              It isn't known who set up that a push deploys these. If it may have been {name}, turn it off and on again in the settings of each app.
            </Alert>
          )}
          {changed.notices_off.length > 0 && (
            <Alert tone="info" title={`Notices stopped: ${changed.notices_off.join(", ")}`}>
              {name} had set these up, and they tell of every project.
            </Alert>
          )}
          {changed.notices_unknown.length > 0 && (
            <Alert tone="warn" title={`Notices that go on: ${changed.notices_unknown.join(", ")}`}>
              They tell of every project, and it isn't known who set them up. If it may have been {name}, remove them in Settings, under Notifications.
            </Alert>
          )}
        </div>
      </Dialog>
    )
  }
  return (
    <Dialog
      open size="wide" title={`What ${name} can reach`} onClose={onClose}
      footer={(
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={busy} onClick={save}>Save</Button>
        </>
      )}
    >
      <div className="mt-4">
        <ReachFields legend="Can reach" choice={choice} onChange={setChoice} projects={projects} />
        <Problem className="mt-3">{problem}</Problem>
      </div>
    </Dialog>
  )
}
