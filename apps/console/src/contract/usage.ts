/** What `/usage` answers: the team's use against its plan. A limit of 0 is no limit, except for apps and mail, where it allows none. */
export type Usage = {
  plan_key: string
  plan_name: string
  apps_used: number
  apps_limit: number
  cpu_millicores_used: number
  cpu_millicores_limit: number
  mem_mb_used: number
  mem_mb_limit: number
  disk_mb_used: number
  disk_mb_limit: number
  domains_used: number
  domains_limit: number
  mailboxes_used: number
  mailboxes_limit: number
  mail_storage_mb_used: number
  mail_storage_mb_limit: number
  /** What the plan stops at the limit. The rest is shown so you can see it coming. */
  enforced: string[]
}
