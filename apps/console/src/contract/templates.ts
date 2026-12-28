/** `GET /apps/catalog`: what can be installed. */
export type AppTemplate = {
  slug: string
  name: string
  description: string
  category: string
  tags: string[]
  /** A file in `public/catalog/logos`, or empty. */
  logo: string
  port: string
}

/** `POST /apps/install`. `project` is the new app's name. */
export type AppInstalled = { ok: boolean; message: string; project: string; domain: string }
