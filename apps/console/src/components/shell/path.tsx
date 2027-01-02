import { unstable_rethrow } from "next/navigation"
import type { ReactNode } from "react"

import { OtherProjects } from "@/components/project/other-projects"
import { pageOf } from "@/components/project/service-page"
import { JumpMenu } from "@/components/ui/jump-menu"
import { segmentOf, type Capabilities, type Place } from "@/contract/plugins"
import type { Service } from "@/contract/projects"
import { findItem, getCapabilities, inProject as withItemsOf } from "@/lib/capabilities"
import { findProject } from "@/lib/find-project"
import { appLink, projectLink } from "@/lib/project-link"

import { Breadcrumbs, type Step } from "./breadcrumbs"
import { OtherDomains } from "./other-domains"

/** Where the open page is, from the parts of its address. */
export async function Path({ parts, env }: { parts: string[]; env?: string }) {
  const steps = await stepsOf(await getCapabilities(), parts, env)
  return steps.length > 0 && <Breadcrumbs steps={steps} />
}

async function stepsOf(capabilities: Capabilities, [first, ...rest]: string[], env?: string): Promise<Step[]> {
  if (first === "projects" && rest.length > 0) return [{ label: "Projects", href: "/projects" }, ...(await inProject(capabilities, rest, env))]
  if (first === "domains" && rest.length > 0) {
    const [name, tab] = rest
    return [
      { label: "Domains", href: "/domains" },
      { label: name, href: `/domains/${encodeURIComponent(name)}`, menu: <OtherDomains name={name} tab={tab} /> },
      ...stepTo(capabilities, "domain_tabs", tab),
    ]
  }
  if (first === "settings") return inPart(capabilities, "team_settings", "Settings", "/settings", rest)
  if (first === "account") return inPart(capabilities, "account_sections", "Your account", "/account", rest)
  if (first === "admin") return inPart(capabilities, "admin_sections", "Platform admin", "/admin", rest)
  if (first === "new") return [{ label: "New" }]
  return stepTo(capabilities, "menu", first)
}

/** The page of a plugin, when it is on. */
function stepTo(capabilities: Capabilities, place: Place, segment?: string): Step[] {
  const item = segment && findItem(capabilities, place, segment)
  return item ? [{ label: item.label }] : []
}

/** A part of the panel with sections. What follows one is what was opened there, such as an account. */
function inPart(capabilities: Capabilities, place: Place, label: string, href: string, [section, ...opened]: string[]): Step[] {
  const [step] = stepTo(capabilities, place, section)
  if (!step) return [{ label, href }]
  if (opened.length === 0) return [{ label, href }, step]
  return [{ label, href }, { ...step, href: `${href}/${section}` }, { label: opened[opened.length - 1] }]
}

async function inProject(all: Capabilities, [slug, tab = "overview", ...rest]: string[], asked?: string): Promise<Step[]> {
  let project
  try {
    project = await findProject(slug, asked)
  } catch (error) {
    unstable_rethrow(error)
    return [] // The page itself says what is wrong.
  }
  if ("missing" in project) return []
  const capabilities = withItemsOf(all, project)
  const env = project.environment.slug
  const pages = capabilities.items.service_pages
  const step = (path: string, menu?: ReactNode): Step => ({ label: project.name, href: projectLink(slug, "overview", { env }), menu: menu ?? <OtherProjects slug={slug} path={path} /> })
  const serviceStep = (service: Service, href?: string): Step => {
    const others = project.services.filter((s) => s.id !== service.id).flatMap((s) => {
      const to = pageOf(project, s, pages)
      return to ? [{ label: s.name, href: to }] : []
    })
    return { label: service.name, href, menu: others.length > 0 && <JumpMenu label="Other services" options={others} /> }
  }

  if (tab === "apps") {
    const [name, appTab, section] = rest
    const service = project.services.find((s) => s.kind === "app" && s.name === name)
    if (!service) return [step("overview")]
    return [
      step("overview"), serviceStep(service, appLink(slug, name, "overview", { env })),
      ...withSection(stepTo(capabilities, "app_tabs", appTab), appLink(slug, name, "settings", { env }), stepTo(capabilities, "app_settings", section)),
    ]
  }
  const page = pages.find((item) => segmentOf(item) === tab)
  if (page) {
    const service = project.services.find((s) => s.kind === page.kind && s.ref === rest[0])
    return [step("overview"), ...(service ? [serviceStep(service)] : [])]
  }
  return [
    step([tab, ...rest].join("/")),
    ...withSection(stepTo(capabilities, "project_tabs", tab), projectLink(slug, "settings", { env }), stepTo(capabilities, "project_settings", rest[0])),
  ]
}

/** Settings, and the section of it that is open. */
const withSection = (tab: Step[], settings: string, section: Step[]): Step[] =>
  section.length > 0 ? [...tab.map((step) => ({ ...step, href: settings })), ...section] : tab
