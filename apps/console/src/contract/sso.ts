/** `GET /sso`, for the team's owners. The client secret is never answered, only whether there is one. */
export type SsoConfig = {
  configured: boolean
  enabled: boolean
  provider_label: string
  issuer: string
  client_id: string
  has_secret: boolean
  /** Separated by commas. Empty means any. */
  allowed_domains: string
  default_role: string
  /** What members reach who join this way without an invitation. `chosen` is nothing until an owner gives them projects. */
  new_people_reach: "all" | "chosen"
}

/** `PUT /sso`. An empty `client_secret` keeps the one that is stored. */
export type SsoChange = Omit<SsoConfig, "configured" | "has_secret"> & { client_secret: string }
