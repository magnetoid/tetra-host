import { AppFrame } from "@/components/project/app-frame"
import type { Search } from "@/lib/search"

type Props = { params: Promise<{ project: string; app: string }>; searchParams: Promise<Search> }

export default async function AppHome({ params, searchParams }: Props) {
  const [{ project, app }, search] = await Promise.all([params, searchParams])
  return <AppFrame slug={decodeURIComponent(project)} app={decodeURIComponent(app)} search={search} />
}
