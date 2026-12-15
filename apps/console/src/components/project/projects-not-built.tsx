import { Later } from "@/components/shell/later"
import { PageHeader } from "@/components/shell/page-header"

/** Shown with a real backend until stage 3 connects projects. Never invented data. */
export function ProjectsNotBuilt() {
  return (
    <>
      <PageHeader title="Projects" />
      <Later title="Your projects" text="Every site and app you run, with its deployments and settings." />
    </>
  )
}
