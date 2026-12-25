/** `GET /console/projects/{slug}/map`: what the map shows beside the project's services. */
export type ProjectMapData = {
  /** Apps whose newest deployment failed. `service` is an id, as everywhere here. */
  problems: { service: string; what: string; deployment: string }[]
  /** The names of what each service keeps on the server. */
  data: { service: string; names: string[] }[]
  /** Why `data` can't be told now. */
  dataNote: string
  /** `source` uses `target`, through these variables. */
  arrows: { source: string; target: string; variables: string[] }[]
  /** Where people put cards. The others arrange themselves. */
  places: CardPlace[]
}

/** `card` is `service:{id}`, or `{plugin}.{item}:{name}` for what a plugin adds. */
export type CardPlace = { card: string; x: number; y: number }

/** The most places the backend takes and keeps. */
export const MOST_PLACES = 500
