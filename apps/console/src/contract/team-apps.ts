/** One row of `GET /teams/{team}/apps`: a service, and where it is. */
export type TeamApp = {
  id: string
  name: string
  kind: "app" | "database"
  external_id: string
  /** Set for a database: the id its page and `/databases` go by. */
  database_id: string | null
  project: { id: string; slug: string; name: string }
  environment: { id: string; slug: string; name: string; kind: "production" | "staging" | "preview" }
}
