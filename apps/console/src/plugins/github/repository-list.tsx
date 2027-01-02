"use client"

import { useRouter } from "next/navigation"
import { useRef, useState, type FormEvent, type ReactNode } from "react"

import { PlaceText } from "@/components/project/place-picker"
import { Problem } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/choice"
import { Dialog } from "@/components/ui/dialog"
import { Field } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import type { GitHubRepositories, GitHubRepository } from "@/contract/github"
import type { AppAdded } from "@/contract/projects"
import { api, reasonOf } from "@/lib/api-client"
import { formatDay } from "@/lib/format"
import { appLink } from "@/lib/project-link"

import type { GitSourceProps } from "../registry"

type Place = Omit<GitSourceProps, "role">
type Choice = { name: string; branch: string; target: string; pushes: boolean; previews: boolean }

const shortName = (repository: string) => repository.slice(repository.indexOf("/") + 1)

/** `start` is the first page, without a search. */
export function RepositoryList({ start, canChange, actions, ...place }: Place & {
  start: GitHubRepositories
  canChange: boolean
  actions: ReactNode
}) {
  const { into, environment, projects } = place
  const router = useRouter()
  const [list, setList] = useState(start)
  const [search, setSearch] = useState("")
  const [problem, setProblem] = useState<string | null>(null)
  const [options, setOptions] = useState<{ repository: GitHubRepository; problem?: string } | null>(null)
  const [deploying, setDeploying] = useState<number | null>(null)
  const sending = useRef(false)
  // Answers can come in another order than they were asked for.
  const latest = useRef(0)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)

  async function read(words: string, page: number) {
    const mine = ++latest.current
    try {
      const found = await api<GitHubRepositories>(`/github/repositories?${new URLSearchParams({ search: words, page: String(page) })}`)
      if (mine !== latest.current) return
      setProblem(null)
      setList((now) => (page > 1 ? { ...found, repositories: [...now.repositories, ...found.repositories] } : found))
    } catch (error) {
      if (mine === latest.current) setProblem(reasonOf(error))
    }
  }

  function look(words: string) {
    setSearch(words)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => void read(words, 1), 250)
  }

  async function deploy(repository: GitHubRepository, choice?: Choice) {
    if (sending.current) return
    sending.current = true
    setDeploying(repository.id)
    const { name, branch, target, pushes, previews } = choice ?? {
      name: shortName(repository.name), branch: repository.defaultBranch, target: into ?? "", pushes: true, previews: false,
    }
    const env = target && target === into ? environment?.slug : undefined
    try {
      const made = await api<AppAdded>("/github/apps", {
        method: "POST",
        body: { repositoryId: repository.id, name, branch, project: target, ...(env && { environment: env }), pushes, previews },
      })
      // Stays busy until the new page is there.
      return router.push(appLink(made.slug, made.app, "deployments", { env, id: made.deploymentId }))
    } catch (error) {
      // Such as a name that is taken. It can be changed there.
      setOptions({ repository, problem: reasonOf(error) })
    }
    sending.current = false
    setDeploying(null)
  }

  return (
    <div className="grid max-w-[760px] gap-4">
      {into && <PlaceText project={projects.find((p) => p.slug === into)?.name} environment={environment?.name} />}
      <div className="flex flex-wrap items-end gap-2.5">
        <Field label="Find a repository" className="min-w-[200px] flex-1">
          <Input type="search" value={search} autoComplete="off" spellCheck={false} onChange={(event) => look(event.target.value)} />
        </Field>
        {actions}
      </div>
      {canChange && (
        <p className="text-[13px] text-muted-foreground">
          Deploy puts a repository's main branch online, and every later push to it. Options lets you choose another branch, name or project.
          Is one missing? Add it at GitHub with "Choose repositories", come back here and refresh the list.
        </p>
      )}
      {!canChange && <p className="text-muted-foreground">An owner or admin of your team can deploy these.</p>}
      <Problem>{problem}</Problem>
      {list.repositories.length === 0 ? (
        <p role="status" className="text-muted-foreground">
          {search.trim() ? "No repository has these words in its name." : "GitHub gave the panel no repositories that you administer."}
        </p>
      ) : (
        <ul aria-label="Repositories" className="divide-y divide-border rounded-2xl border border-border">
          {list.repositories.map((repository) => (
            <li key={repository.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
              <div className="min-w-0 flex-1 basis-48">
                <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="font-medium wrap-anywhere">{repository.name}</span>
                  {repository.private && <Badge>Private</Badge>}
                </p>
                <p className="text-[13px] wrap-anywhere text-muted-foreground">
                  {[
                    repository.pushedAt && `Last push ${formatDay(repository.pushedAt)}`,
                    repository.apps.length > 0 && `deployed as ${repository.apps.join(", ")}`,
                  ].filter(Boolean).join(", ") || "Nothing pushed yet"}
                </p>
              </div>
              {canChange && (repository.fresh ? (
                <div className="flex items-center gap-4">
                  <Button variant="link" aria-label={`Options for ${repository.name}`} disabled={deploying !== null} onClick={() => setOptions({ repository })}>
                    Options
                  </Button>
                  <Button aria-label={`Deploy ${repository.name}`} disabled={deploying !== null} onClick={() => void deploy(repository)}>
                    {deploying === repository.id ? "Deploying…" : "Deploy"}
                  </Button>
                </div>
              ) : <span className="text-[13px] text-muted-foreground">Refresh the list to deploy it</span>)}
            </li>
          ))}
        </ul>
      )}
      {list.page < list.pages && (
        <div><Button onClick={() => void read(search, list.page + 1)}>{`Show more of ${list.total}`}</Button></div>
      )}
      {options && (
        <Options
          key={options.repository.id} {...place} {...options} busy={deploying !== null}
          onDeploy={(choice) => void deploy(options.repository, choice)} onClose={() => setOptions(null)}
        />
      )}
    </div>
  )
}

/** What one click chooses by itself. */
function Options({ repository, problem, projects, into, busy, onDeploy, onClose }: Place & {
  repository: GitHubRepository
  problem?: string
  busy: boolean
  onDeploy: (choice: Choice) => void
  onClose: () => void
}) {
  const [choice, setChoice] = useState<Choice>({
    name: shortName(repository.name), branch: repository.defaultBranch, target: into ?? "", pushes: true, previews: false,
  })
  const set = (change: Partial<Choice>) => setChoice((now) => ({ ...now, ...change }))

  function submit(event: FormEvent) {
    event.preventDefault()
    onDeploy(choice)
  }

  return (
    <Dialog
      open size="middle" title={`Deploy ${repository.name}`} onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" form="deploy-options" variant="primary" disabled={busy}>Deploy</Button>
        </>
      }
    >
      <form id="deploy-options" noValidate onSubmit={submit} className="mt-4 grid gap-4">
        {!into && projects.length > 0 && (
          <Field label="Add it to">
            <Select value={choice.target} onChange={(event) => set({ target: event.target.value })}>
              <option value="">A new project</option>
              {projects.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
            </Select>
          </Field>
        )}
        <Field label={choice.target ? "App name" : "Project name"}>
          <Input value={choice.name} autoComplete="off" onChange={(event) => set({ name: event.target.value })} />
        </Field>
        <Field label="Branch to deploy">
          <Input value={choice.branch} autoComplete="off" spellCheck={false} onChange={(event) => set({ branch: event.target.value })} />
        </Field>
        <div className="grid gap-2.5">
          <Checkbox label="Deploy every push to this branch" checked={choice.pushes} onChange={(event) => set({ pushes: event.target.checked })} />
          <Checkbox
            label="Make a preview of each other branch" about="Previews use the app's own variables."
            checked={choice.previews} onChange={(event) => set({ previews: event.target.checked })}
          />
        </div>
        <Problem>{problem}</Problem>
      </form>
    </Dialog>
  )
}
