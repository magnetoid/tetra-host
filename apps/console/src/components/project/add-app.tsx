import { NewMenu } from "@/components/shell/new-menu"
import type { Item } from "@/contract/plugins"
import type { ProjectDetail } from "@/contract/projects"

/** For a project, or an environment, that has no app yet. */
export function AddApp({ project, newItems }: { project: ProjectDetail; newItems: Item[] }) {
  const { slug, kind } = project.environment
  return (
    <section className="py-2">
      <p className="mb-4">Add an app to put this project online.</p>
      <NewMenu items={newItems} project={project.slug} env={kind === "production" ? undefined : slug} />
    </section>
  )
}
