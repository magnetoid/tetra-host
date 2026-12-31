import { StoreIcon } from "lucide-react"
import Link from "next/link"

import { placesFor } from "@/components/project/places"
import { PageHeader } from "@/components/shell/page-header"
import { Button } from "@/components/ui/button"
import { Empty } from "@/components/ui/empty"
import type { MarketplaceApp, MarketplaceList } from "@/contract/templates"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { ApiError } from "@/lib/errors"

import type { MenuScreenProps } from "../registry"
import { marketplaceLink } from "./address"
import { AppPage } from "./app-page"
import { AppShelf } from "./app-shelf"

/** Every app that can be installed, or the page of one: `?app=`. */
export async function Marketplace({ searchParams }: MenuScreenProps) {
  if (searchParams.app) return <OneApp id={searchParams.app} from={searchParams} />
  const { categories, apps } = await api<MarketplaceList>("/marketplace")
  return (
    <>
      <PageHeader title="Marketplace" />
      <AppShelf categories={categories} apps={apps} />
    </>
  )
}

async function OneApp({ id, from }: { id: string; from: MenuScreenProps["searchParams"] }) {
  const [app, places, { person }] = await Promise.all([read(id), placesFor(from.project), getCapabilities()])
  if (!app) {
    return (
      <>
        <PageHeader title="Marketplace" />
        <Empty icon={StoreIcon} title="This app isn't in the marketplace." action={<Button asChild><Link href={marketplaceLink(from)}>See all apps</Link></Button>} />
      </>
    )
  }
  return <AppPage app={app} places={places} env={from.env} back={marketplaceLink(from)} mayInstall={person.role !== "member"} />
}

async function read(id: string): Promise<MarketplaceApp | null> {
  try {
    return await api<MarketplaceApp>(`/marketplace/${encodeURIComponent(id)}`)
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null
    throw error
  }
}
