/** `GET /console/projects/{slug}/volumes`. Host paths are never sent. */
export type Mount = {
  service: string
  type: "volume" | "bind" | "tmpfs" | string
  /** Empty unless it is a volume. */
  name: string
  destination: string
  readOnly: boolean
}

/** A folder that an app from Git keeps: what its next deployment gets. */
export type KeptFolder = {
  name: string
  path: string
  attached: boolean
  /** The version that runs has it at this folder. `null` is unknown: the server didn't say. */
  inUse: boolean | null
  holdsFiles: boolean | null
}

export type Volumes = {
  app: string | null
  /** Its name in `/apps/{project}/volumes`, where the changes go. */
  project: string | null
  note: string
  canChange: boolean
  fromGit: boolean
  preview: boolean
  mounts: Mount[]
  volumes: KeptFolder[]
}
