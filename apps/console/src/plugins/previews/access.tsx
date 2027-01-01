"use client"

import { useState } from "react"

import { Avatar } from "@/components/ui/avatar"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/choice"
import { Dialog } from "@/components/ui/dialog"
import { FieldSet } from "@/components/ui/field"
import { Select } from "@/components/ui/select"
import { Cell, Row, Table } from "@/components/ui/table"

import { Line, Lines, Part, pretend, Preview } from "./preview"

const ROLES = [
  ["Owner", "Everything, also closing the account and who else is an owner."],
  ["Admin", "People, projects, domains and settings."],
  ["Developer", "Deploys, variables and logs in the projects they are given."],
  ["Billing", "Invoices, the plan and how you pay. No projects."],
  ["Viewer", "Looks at projects and logs. Can't change anything or read secrets."],
] as const
const PROJECTS = ["Harbor Cafe", "Atlas Docs", "Field Notes"]
const PEOPLE = [
  { name: "Sam Reed", email: "sam@northlight.example", role: "Owner", projects: PROJECTS },
  { name: "Ada Lind", email: "ada@northlight.example", role: "Developer", projects: ["Harbor Cafe", "Field Notes"] },
  { name: "Jon Park", email: "jon@northlight.example", role: "Viewer", projects: ["Atlas Docs"] },
  { name: "Mia Costa", email: "mia@northlight.example", role: "Billing", projects: [] as string[] },
]
/** These see every project, or none. */
const FIXED: Record<string, string> = { Owner: "All projects", Admin: "All projects", Billing: "No projects" }

export function AccessScreen() {
  const [people, setPeople] = useState(PEOPLE)
  const [open, setOpen] = useState<(typeof PEOPLE)[number] | null>(null)
  const change = (email: string, to: Partial<(typeof PEOPLE)[number]>) =>
    setPeople((all) => all.map((p) => (p.email === email ? { ...p, ...to } : p)))

  return (
    <Preview title="Roles and access" text="What each person may do, and in which projects.">
      <Table label="People" columns={["Person", "Role", "Projects"]}>
        {people.map((person) => (
          <Row key={person.email}>
            <Cell className="basis-full">
              <span className="flex items-center gap-3">
                <Avatar name={person.name} />
                <span className="min-w-0">
                  <span className="block font-medium">{person.name}</span>
                  <span className="block text-[13px] text-muted-foreground">{person.email}</span>
                </span>
              </span>
            </Cell>
            <Cell>
              <Select aria-label={`Role of ${person.name}`} value={person.role} onChange={(event) => change(person.email, { role: event.target.value })}>
                {ROLES.map(([role]) => <option key={role}>{role}</option>)}
              </Select>
            </Cell>
            <Cell>
              {FIXED[person.role] ?? (
                <Button variant="link" className="whitespace-normal" onClick={() => setOpen(person)}>
                  {person.projects.join(", ") || "Choose projects"}<span className="sr-only">, projects of {person.name}</span>
                </Button>
              )}
            </Cell>
          </Row>
        ))}
      </Table>
      <div><Button variant="primary" onClick={() => pretend("nobody's access changed.")}>Save access</Button></div>

      <Part title="What the roles can do">
        <Lines label="Roles">{ROLES.map(([role, about]) => <Line key={role} title={role} about={about} />)}</Lines>
      </Part>

      {open && (
        <ProjectsOf
          person={open} onClose={() => setOpen(null)}
          onChoose={(projects) => { change(open.email, { projects }); setOpen(null) }}
        />
      )}
    </Preview>
  )
}

function ProjectsOf({ person, onChoose, onClose }: { person: (typeof PEOPLE)[number]; onChoose: (projects: string[]) => void; onClose: () => void }) {
  const [chosen, setChosen] = useState(person.projects)
  return (
    <Dialog
      open onClose={onClose} title={`Projects of ${person.name}`} text="They don't see that the others exist."
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={() => onChoose(chosen)}>Choose</Button></>}
    >
      <FieldSet legend="Projects" className="mt-[18px]">
        {PROJECTS.map((project) => (
          <Checkbox
            key={project} label={project} checked={chosen.includes(project)}
            onChange={(event) => setChosen(event.target.checked ? [...chosen, project] : chosen.filter((p) => p !== project))}
          />
        ))}
      </FieldSet>
    </Dialog>
  )
}
