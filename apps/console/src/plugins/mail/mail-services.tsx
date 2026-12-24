import Link from "next/link"

import { PluginServices } from "@/components/project/service-group"
import type { ProjectMail } from "@/contract/mail"
import { projectLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"

/** The project's mail domains among its services. */
export function MailServices({ project: { slug } }: ProjectScreenProps) {
  return (
    <PluginServices<ProjectMail>
      title="Mail"
      path={`/console/projects/${encodeURIComponent(slug)}/mail`}
      none={<>No mail yet. <Link href={projectLink(slug, "mail")} className="text-link hover:underline">Open Mail</Link></>}
      rows={({ domains }) => domains.map((d) => ({
        name: d.name,
        href: `/domains/${encodeURIComponent(d.name)}/mail`,
        detail: `${d.mailboxes} ${d.mailboxes === 1 ? "mailbox" : "mailboxes"}, ${d.aliases} ${d.aliases === 1 ? "forward" : "forwards"}`,
        state: { good: d.active, label: d.active ? "On" : "Off" },
      }))}
    />
  )
}
