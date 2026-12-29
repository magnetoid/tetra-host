import { Mail } from "lucide-react"
import Link from "next/link"

import type { ProjectMail } from "@/contract/mail"
import { projectLink } from "@/lib/project-link"

import type { ServiceSource } from "../registry"

/** The project's mail domains among its services. */
export const mailServices: ServiceSource<ProjectMail> = {
  icon: Mail,
  onMap: true,
  path: ({ slug }) => `/console/projects/${encodeURIComponent(slug)}/mail`,
  none: ({ slug }) => (
    <>No mail yet. <Link href={projectLink(slug, "mail")} className="text-link hover:underline">Open Mail</Link></>
  ),
  rows: ({ domains }, { slug }) => domains.map((d) => ({
    name: d.name,
    href: `${projectLink(slug, "mail")}?${new URLSearchParams({ mail: d.name })}`,
    detail: `${d.mailboxes} ${d.mailboxes === 1 ? "mailbox" : "mailboxes"}, ${d.aliases} ${d.aliases === 1 ? "forward" : "forwards"}`,
    state: { tone: d.active ? "ok" : "off", words: [{ text: d.active ? "On" : "Off" }] },
  })),
}
