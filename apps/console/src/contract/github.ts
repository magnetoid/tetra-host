/** `GET /admin/github`: the panel's own app at GitHub. Its keys are never part of it. */
export type GitHubSetup = {
  ready: boolean
  /** Why it can't be set up. */
  problem: string
  name: string
  owner: string
  address: string
  madeAt: string | null
  /** When GitHub sent something last. */
  heardAt: string | null
  /** GitHub no longer takes the panel's key. */
  broken: boolean
  /** The panel has another address now than the one GitHub was told. */
  moved: boolean
  teams: number
  apps: number
}

/** Where the browser goes. With a `manifest` it posts that there. */
export type ToGitHub = { address: string; manifest: string }

/** `POST /github/connect/finish`. */
export type GitHubConnected = {
  backTo: string
  /** Where the browser has to go on to. */
  install: string
  /** GitHub gave the panel no repository that this person administers. */
  nothing: boolean
}

export type GitHubConnection = {
  id: string
  account: string
  connectedBy: string
  githubLogin: string
  connectedAt: string
  suspended: boolean
  repositories: number
  /** Repositories that weren't taken, because nobody who connected administers them. */
  leftOut: number
  apps: string[]
}

/** `GET /github`. */
export type GitHubOfTeam = { ready: boolean; connections: GitHubConnection[] }

export type GitHubRepository = {
  id: number
  name: string
  private: boolean
  defaultBranch: string
  pushedAt: string | null
  /** False when the list is too old to make an app from it. */
  fresh: boolean
  /** The apps that are made from it. */
  apps: string[]
}

/** `GET /github/repositories?search&page`. */
export type GitHubRepositories = { repositories: GitHubRepository[]; total: number; page: number; pages: number }

/** `GET /console/projects/{slug}/github?env&app`. */
export type AppOnGitHub = {
  ready: boolean
  linked: boolean
  /** owner/name, "" when the code isn't at GitHub. */
  repository: string
  /** Why its code can't be read now. */
  problem: string
  /** Why the last push did nothing. */
  note: string
  pushes: boolean
  previews: boolean
  /** The app can be read through the connection from now on. */
  canLink: { fresh: boolean } | null
  /** Its own webhooks that ended just now. */
  oldWebhooks: string[]
}
