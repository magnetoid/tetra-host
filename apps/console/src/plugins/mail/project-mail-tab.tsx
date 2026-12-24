import Link from "next/link"

import type { HeldMessage, MailDomainDetail, ProjectMail } from "@/contract/mail"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { ApiError } from "@/lib/errors"

import type { ProjectScreenProps } from "../registry"
import { MailDomain } from "./mail-domain"
import { BringMailHere, LetMailGo } from "./project-mail"
import { canManage } from "./rules"
import { SetUpMail } from "./set-up-mail"

/** The mail of a project: everything about each of its mail domains, and those it can take in. */
export async function ProjectMailTab({ project: { slug }, searchParams }: ProjectScreenProps) {
  const [read, { person }] = await Promise.all([readMail(slug, searchParams.mail), getCapabilities()])
  if (!read) return <p className="max-w-[760px]">Mail can't be reached right now. Nothing about this project's mail has changed.</p>
  const { mail, open } = read
  const canChange = canManage(person.role)
  return (
    <div className="grid gap-10">
      {mail.domains.length > 1 && (
        <nav aria-label="Mail domains" className="flex flex-wrap gap-2">
          {mail.domains.map(({ name }) => (
            <Link
              key={name} href={`/projects/${encodeURIComponent(slug)}/mail?${new URLSearchParams({ mail: name })}`}
              aria-current={name === open?.detail.domain ? "page" : undefined}
              className="rounded-md border border-border px-3 py-1.5 wrap-anywhere aria-[current=page]:border-foreground aria-[current=page]:font-medium"
            >
              {name}
            </Link>
          ))}
        </nav>
      )}

      {open ? (
        <div>
          <div className="mb-6 flex flex-wrap items-center gap-3">
            <h2 className="mr-auto text-lg font-semibold wrap-anywhere">{open.detail.domain}</h2>
            {canChange && open.byHand && <LetMailGo project={slug} domain={open.detail.domain} />}
          </div>
          <MailDomain
            key={open.detail.domain} initial={open.detail} held={open.held} keptHere={open.keptHere} canChange={canChange}
          />
        </div>
      ) : (
        <section aria-labelledby="no-project-mail" className="max-w-[760px]">
          <h2 id="no-project-mail" className="text-base font-semibold">No mail in this project yet</h2>
          <p className="mt-1.5 text-muted-foreground">
            {mail.unlinked.length || mail.canSetUp.length
              ? "Choose a domain below. Its mailboxes, aliases and mail records are then managed here."
              : "Mail works on a domain of your own. Add one to an app of this project first, or under Domains."}
          </p>
          {!mail.unlinked.length && !mail.canSetUp.length && (
            <p className="mt-3 flex gap-4">
              <Link href={`/projects/${encodeURIComponent(slug)}/domains`} className="text-link hover:underline">This project's domains</Link>
              <Link href="/domains" className="text-link hover:underline">All domains</Link>
            </p>
          )}
        </section>
      )}

      {mail.canSetUp.map((name) => (
        <SetUpMail key={name} domain={name} setup={{ allowed: true, reason: "" }} canChange={canChange} project={slug} />
      ))}
      {mail.unlinked.length > 0 && <BringMailHere project={slug} domains={mail.unlinked} canChange={canChange} />}
    </div>
  )
}

type Read = { mail: ProjectMail; open: { detail: MailDomainDetail; held: HeldMessage[]; keptHere: boolean; byHand: boolean } | null }

/** Null when the mail server is silent. */
async function readMail(slug: string, wanted: string | undefined): Promise<Read | null> {
  try {
    const mail = await api<ProjectMail>(`/console/projects/${encodeURIComponent(slug)}/mail`)
    const chosen = mail.domains.find((d) => d.name === wanted) ?? mail.domains[0]
    if (!chosen) return { mail, open: null }
    const [detail, held] = await Promise.all([
      api<MailDomainDetail>(`/mail/domains/${encodeURIComponent(chosen.name)}`),
      api<HeldMessage[]>(`/mail/quarantine?${new URLSearchParams({ domain: chosen.name })}`),
    ])
    return { mail, open: { detail, held, keptHere: chosen.keptHere, byHand: chosen.byHand } }
  } catch (error) {
    if (error instanceof ApiError && error.status === 503) return null
    throw error
  }
}
