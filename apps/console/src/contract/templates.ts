/** One app in the marketplace, whatever number of kinds it comes in. */
export type MarketplaceEntry = {
  id: string
  name: string
  description: string
  category: string
  tags: string[]
  /** A file in `public/catalog/logos`, or empty. */
  logo: string
  popular: boolean
}

/** `GET /marketplace`. */
export type MarketplaceList = { categories: string[]; apps: MarketplaceEntry[] }

/** One way to install an app, such as "With MariaDB". `slug` is what installing takes. */
export type MarketplaceKind = {
  slug: string
  /** Empty when it is the only one. */
  label: string
  recommended: boolean
  /** `version` is empty when it's whatever is newest on the day of the installation. */
  parts: { name: string; image: string; version: string }[]
  /** The most that all parts together may take. */
  memory_mb: number
  /** Ports of the server that it opens. `server` is null when any free one is taken. */
  ports: { server: number | null; app: number; protocol: string }[]
}

/** `GET /marketplace/{id}`. */
export type MarketplaceApp = MarketplaceEntry & { documentation: string; source: string; kinds: MarketplaceKind[] }

/** `POST /apps/install`. `project` is the new app's name, `placed_in` the address of the project made for it, or empty. */
export type AppInstalled = {
  ok: boolean; message: string; project: string; domain: string; placed_in: string
  /** Says how far the installation is. */
  deployment_id: string
  /** Where it goes, to try again there. */
  environment_id: string
}

/** A project on GitHub that people host themselves. Its name and description are written by its makers. */
export type PopularApp = {
  /** Such as "n8n-io/n8n". */
  repo: string
  name: string
  description: string
  stars: number
  /** Stars of the last day, or null when that isn't known. */
  gained: number | null
  /** The app of the marketplace that it is, or null: then it can't be installed from here. */
  app: string | null
  category: string
  logo: string
}

/** `GET /marketplace/popular`. */
export type PopularApps = {
  /** Null until the first count. */
  counted_at: string | null
  /** Empty until the second count. */
  today: PopularApp[]
  top: PopularApp[]
  /** Only platform admins see what is hidden. */
  hidden: string[]
}
