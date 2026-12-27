import type { ActivityEvent } from "@/contract/team"

/** What each recorded action says, about `{t}`, its target. Unknown ones are spelled out as they are. */
const SAID: Record<string, string> = {
  "project.create": "made the project {t}",
  "project.rename": "renamed the project {t}",
  "project.delete": "deleted the project {t}",
  "environment.create": "added the environment {t}",
  "environment.delete": "deleted the environment {t}",
  "app.install": "installed {t}",
  "app.remove": "removed {t}",
  "app.data_delete": "deleted the kept data of {t}",
  "app.start": "started {t}",
  "app.stop": "stopped {t}",
  "app.up": "started {t}",
  "app.down": "stopped {t}",
  "app.restart": "restarted {t}",
  "app.move": "moved {t}",
  "app.settings": "changed the settings of {t}",
  "app.variables.set": "changed variables of {t}",
  "app.variables.remove": "removed a variable of {t}",
  "app.pushes.on": "turned on deploys on push for {t}",
  "app.pushes.off": "turned off deploys on push for {t}",
  "deploy.succeeded": "deployed {t}",
  "deploy.failed": "had a failed deployment of {t}",
  "domain.add": "added the domain {t}",
  "domain.verify": "verified the domain {t}",
  "domain.delete": "removed the domain {t}",
  "dns.record_add": "added a DNS record to {t}",
  "dns.record_change": "changed a DNS record of {t}",
  "dns.record_delete": "deleted a DNS record of {t}",
  "database.create": "made the database {t}",
  "database.delete": "deleted the database {t}",
  "database.backup": "backed up {t}",
  "database.restore": "restored {t} from a backup",
  "mail.domain_add": "turned on mail for {t}",
  "mail.domain_delete": "turned off mail for {t}",
  "mail.mailbox_add": "made the mailbox {t}",
  "mail.mailbox_delete": "deleted the mailbox {t}",
  "mail.restore": "started bringing back mail of {t}",
  "mail.alias_add": "added the forward {t}",
  "mail.alias_delete": "removed the forward {t}",
  "plugin.switch_on": "turned on {t}",
  "plugin.switch_off": "turned off {t}",
  "plugin.settings": "changed the settings of {t}",
  "account.create": "made this account",
  "team.rename": "renamed the team",
  "team.invite": "invited {t}",
  "team.invite_cancel": "cancelled the invitation of {t}",
  "team.role": "changed the role of {t}",
  "team.remove": "removed {t} from the team",
  "team.ai_apps": "disconnected the AI apps of {t}",
  "mcp.connect": "connected the AI app {t}",
  "mcp.ended": "lost the AI app {t}: an old code or token of it was used again",
  "mcp.disconnect": "disconnected the AI app {t}",
  "api_token.create": "made an access key",
  "api_token.revoke": "revoked an access key",
}

/** Targets written as `{team}/{stack}` name the team first: that part says nothing here. */
const TEAM_FIRST = /^(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|team)\//

export function describe(event: ActivityEvent, teamSlug: string): string {
  const target = event.target.replace(TEAM_FIRST, "").replace(new RegExp(`^${teamSlug}/`), "")
  const said = SAID[event.action]
  if (said) return said.replace("{t}", target)
  return `${event.action.replaceAll(/[._]/g, " ")} ${target}`.trim()
}
