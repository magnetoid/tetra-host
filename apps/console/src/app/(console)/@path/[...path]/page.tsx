import { Path } from "@/components/shell/path"
import { firstOfEach, type Search } from "@/lib/search"

/** The path of whatever page is open, for the row on top. */
export default async function PathSlot({ params, searchParams }: { params: Promise<{ path: string[] }>; searchParams: Promise<Search> }) {
  const [{ path }, search] = await Promise.all([params, searchParams])
  return <Path parts={path.map(decodeURIComponent)} env={firstOfEach(search).env} />
}
