import { ChevronLeft } from "lucide-react"
import Link from "next/link"
import type { ReactNode } from "react"

import { problemOf } from "@/components/project/service-state"
import { Badge, type BadgeTone } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { MeasuredUse } from "@/components/usage/measured-use"
import type { AccountDetail } from "@/contract/accounts"
import type { ProjectSummary } from "@/contract/projects"
import type { MeasuredUse as Measured, Plan } from "@/contract/usage"
import { api } from "@/lib/api-server"
import { isNotFound } from "@/lib/errors"
import { formatDay } from "@/lib/format"
import { roleOf } from "@/lib/role-words"

import { AccountPeople } from "./account-people"
import { answerTo } from "./answer-to"
import { CancelOwnerLink } from "./cancel-owner-link"
import { ChangePlan } from "./change-plan"
import { MakeOwnerLink } from "./make-owner-link"
import { TeamActions } from "./team-actions"
import { STATE, STATE_TONE } from "./words"

const SMALL = "text-[13px] text-muted-foreground"

/** One account: whose it is, what it uses, its people and its projects. */
export async function AccountPage({ slug }: { slug: string }) {
  const [account, plans, measured] = await Promise.all([
    find(slug), answerTo<Plan[]>("/plans"), answerTo<Measured>(`/admin/usage/${encodeURIComponent(slug)}?period=30d`),
  ])
  if (!account) {
    return (
      <section>
        <p className="mb-4 font-medium">There is no account here.</p>
        <Button asChild><Link href="/admin/accounts">All accounts</Link></Button>
      </section>
    )
  }
  const others = account.invites.filter((i) => i.role !== "owner")
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-8">
      <header>
        <Link href="/admin/accounts" className="inline-flex items-center gap-1 text-[13px] text-muted-foreground hover:text-foreground">
          <ChevronLeft aria-hidden="true" className="size-3.5" /> All accounts
        </Link>
        <div className="mt-2 flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <h2 className="text-xl font-semibold wrap-anywhere">{account.name}</h2>
              <Badge tone={STATE_TONE[account.status]}>{STATE[account.status]}</Badge>
            </div>
            <p className={`mt-1 ${SMALL}`}>{account.slug}</p>
            {account.is_platform && <p className={SMALL}>This panel</p>}
          </div>
          {!account.is_platform && (
            <div className="flex flex-wrap gap-2">
              {plans && plans.length > 0 && account.status !== "rejected" && <ChangePlan account={account} plans={plans} />}
              <TeamActions account={account} />
            </div>
          )}
        </div>
      </header>
      <Part id="owner" title="Owner"><Owner account={account} /></Part>
      <Part id="use" title="Use"><Use account={account} /></Part>
      {measured && <Part id="measured" title="Used in the last 30 days"><MeasuredUse use={measured} heading="h4" /></Part>}
      <Part id="people" title="People">
        {account.team.length > 0 ? <AccountPeople account={account} /> : <p className="text-muted-foreground">Nobody is in this account yet.</p>}
        {others.length > 0 && (
          <ul aria-label="Invited" className="mt-3 grid gap-1">
            {others.map((i) => (
              <li key={i.id} className={`wrap-anywhere ${SMALL}`}>{`${i.email} is invited as ${roleOf(i.role).toLowerCase()}, until ${formatDay(i.expires_at)}`}</li>
            ))}
          </ul>
        )}
      </Part>
      <Part id="projects" title="Projects"><Projects projects={account.project_list} /></Part>
    </div>
  )
}

/** Null when there is none. */
async function find(slug: string): Promise<AccountDetail | null> {
  try {
    return await api<AccountDetail>(`/admin/accounts/${encodeURIComponent(slug)}`)
  } catch (error) {
    if (isNotFound(error)) return null
    throw error
  }
}

function Part({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id}>
      <h3 id={id} className="mb-3 text-base font-semibold">{title}</h3>
      {children}
    </section>
  )
}

function Owner({ account }: { account: AccountDetail }) {
  const owners = account.team.filter((p) => p.role === "owner")
  const invited = account.invites.filter((i) => i.role === "owner")
  const mayInvite = account.status !== "rejected" && !account.is_platform
  return (
    <div className="grid gap-3">
      {owners.map((owner) => (
        <div key={owner.id}>
          {owner.name && <p className="font-medium">{owner.name}</p>}
          <p className={`wrap-anywhere ${SMALL}`}>{owner.email}</p>
          <p className={SMALL}>{owner.last_sign_in ? `Last sign-in ${formatDay(owner.last_sign_in)}` : "Never signed in"}</p>
        </div>
      ))}
      {owners.length === 0 && <p>{account.is_platform ? "Platform admins look after this account." : "No owner yet"}</p>}
      {invited.map((i) => (
        <div key={i.id} className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <p className="min-w-0 wrap-anywhere text-muted-foreground">
            {new Date(i.expires_at) > new Date()
              ? `${i.email} hasn't used the link yet. It works until ${formatDay(i.expires_at)}.`
              : `The link for ${i.email} ran out on ${formatDay(i.expires_at)}.`}
          </p>
          {mayInvite && <MakeOwnerLink account={account} email={i.email} />}
          <CancelOwnerLink slug={account.slug} invite={i} />
        </div>
      ))}
      {owners.length === 0 && mayInvite && <div><MakeOwnerLink account={account} another={invited.length > 0} /></div>}
    </div>
  )
}

const ofLimit = (used: number | null, limit: number | null) =>
  used === null ? "Unknown" : limit === null ? String(used) : `${used} of ${limit}`

function Use({ account: { use, plan_name, is_platform } }: { account: AccountDetail }) {
  const numbers = [
    ["Apps", ofLimit(use.apps, use.apps_limit)],
    ["Domains", ofLimit(use.domains, use.domains_limit)],
    ["Mailboxes", ofLimit(use.mailboxes, use.mailboxes_limit)],
  ]
  return (
    <>
      <dl className="flex flex-wrap gap-x-8 gap-y-3">
        {numbers.map(([term, value]) => (
          <div key={term}>
            <dt className="text-[13px] text-muted-foreground">{term}</dt>
            <dd className="text-lg font-medium tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {plan_name && !is_platform && <p className={`mt-3 ${SMALL}`}>{`Plan: ${plan_name}`}</p>}
    </>
  )
}

const RUNS: Record<ProjectSummary["state"], [string, BadgeTone]> = {
  live: ["Live", "ok"], stopped: ["Stopped", "off"], unknown: ["Unknown", "warn"], empty: ["Empty", "off"],
}

function Projects({ projects }: { projects: ProjectSummary[] }) {
  if (projects.length === 0) return <p className="text-muted-foreground">It has no projects yet.</p>
  return (
    <ul className="divide-y divide-border rounded-2xl border border-border bg-card">
      {projects.map((project) => {
        const [state, tone] = RUNS[project.state]
        return (
          <li key={project.slug} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
            <div className="min-w-0 flex-1 basis-[180px]">
              <p className="font-medium wrap-anywhere">{project.name}</p>
              {project.address && <p className={`wrap-anywhere ${SMALL}`}>{project.address}</p>}
              {project.problems.map((p) => (
                <p key={`${p.ref} ${p.what}`} className="text-[13px] wrap-anywhere text-status-err">{problemOf(p)}</p>
              ))}
            </div>
            <Badge tone={tone}>{state}</Badge>
          </li>
        )
      })}
    </ul>
  )
}
