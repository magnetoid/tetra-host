/** `/repositories/*`: the deploy key with which a team reads a private repository. The private half is never sent. */
export type KeyHalf = { public_key: string; fingerprint: string; made_at: string; checked_at: string | null }

export type RepositoryKey = {
  /** Empty: the panel knows no SSH address for this repository. */
  repository: string
  address: string
  /** The page of the Git host where a deploy key is added. Empty for a host the panel doesn't know. */
  add_url: string
  in_use: KeyHalf | null
  /** Made, and not yet seen to work. */
  waiting: KeyHalf | null
  host_fingerprint: string
  /** Who the host says it is now, when that isn't who it was. */
  offered_host_fingerprint: string
}

export type RepositoryCheck = {
  readable: boolean
  /** "old_key" and "public" come with a repository that can be read, only not with the new key yet. */
  reason: "" | "no_access" | "host_changed" | "not_public" | "moved" | "no_answer" | "key_lost" | "old_key" | "public"
  message: string
  key: RepositoryKey
}
