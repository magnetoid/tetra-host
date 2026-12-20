/** `GET /console/projects/{slug}/volumes`. Host paths are never sent. */
export type Mount = {
  service: string
  type: "volume" | "bind" | "tmpfs" | string
  /** Empty unless it is a volume. */
  name: string
  destination: string
  readOnly: boolean
}

export type Volumes = { app: string | null; note: string; mounts: Mount[] }
