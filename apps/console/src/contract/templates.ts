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
export type AppInstalled = { ok: boolean; message: string; project: string; domain: string; placed_in: string }
