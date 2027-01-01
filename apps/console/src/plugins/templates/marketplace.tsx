import { StoreIcon } from "lucide-react"
import Link from "next/link"
import { Suspense } from "react"

import { placesFor } from "@/components/project/places"
import { PageHeader } from "@/components/shell/page-header"
import { Button } from "@/components/ui/button"
import { Empty } from "@/components/ui/empty"
import { Loading, Skeleton } from "@/components/ui/skeleton"
import type { MarketplaceApp, MarketplaceList } from "@/contract/templates"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { ApiError } from "@/lib/errors"

import type { MenuScreenProps } from "../registry"
import { marketplaceLink } from "./address"
import { AppDetails } from "./app-details"
import { AppDialog } from "./app-dialog"
import { AppShelf } from "./app-shelf"

const NOT_HERE = "This app isn't in the marketplace."

/** Every app that can be installed, with one of them in a window over the list: `?app=`. */
export async function Marketplace({ searchParams }: MenuScreenProps) {
  const { categories, apps } = await api<MarketplaceList>("/marketplace")
  const app = apps.find(({ id }) => id === searchParams.app)
  const back = marketplaceLink(searchParams)
  if (searchParams.app && !app) {
    return (
      <>
        <PageHeader title="Marketplace" />
        <Empty icon={StoreIcon} title={NOT_HERE} action={<Button asChild><Link href={back}>See all apps</Link></Button>} />
      </>
    )
  }
  return (
    <>
      <PageHeader title="Marketplace" />
      <AppShelf categories={categories} apps={apps} />
      {app && (
        <AppDialog key={app.id} app={app} back={back}>
          <Suspense fallback={<Loading className="gap-3"><Skeleton className="w-3/4" /><Skeleton className="w-1/2" /><Skeleton className="w-2/3" /></Loading>}>
            <OneApp id={app.id} from={searchParams} />
          </Suspense>
        </AppDialog>
      )}
    </>
  )
}

async function OneApp({ id, from }: { id: string; from: MenuScreenProps["searchParams"] }) {
  const [app, places, { person }] = await Promise.all([read(id), placesFor(from.project), getCapabilities()])
  if (!app) return <p>{NOT_HERE}</p>
  return <AppDetails app={app} places={places} env={from.env} mayInstall={person.role !== "member"} />
}

async function read(id: string): Promise<MarketplaceApp | null> {
  try {
    return await api<MarketplaceApp>(`/marketplace/${encodeURIComponent(id)}`)
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null
    throw error
  }
}
