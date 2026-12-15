import { SwitchedOff } from "@/components/shell/not-available"
import { Page, PageHeader } from "@/components/shell/page-header"
import { getCapabilities } from "@/lib/capabilities"
import { openScreen } from "@/lib/open-screen"
import type { Search } from "@/components/project/project-frame"

const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value)

export default async function NewPage({
  params,
  searchParams,
}: {
  params: Promise<{ item: string }>
  searchParams: Promise<Search>
}) {
  const [{ item }, { project, env }] = await Promise.all([params, searchParams])
  const capabilities = await getCapabilities()
  const screen = openScreen(capabilities, "new_items", item, { project: first(project), env: first(env) })
  return (
    <Page>
      {screen ? (
        <>
          <PageHeader title="New" />
          {screen}
        </>
      ) : (
        <SwitchedOff role={capabilities.person.role} />
      )}
    </Page>
  )
}
