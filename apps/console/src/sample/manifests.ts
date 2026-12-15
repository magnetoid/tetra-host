import type { PluginManifest } from "@/contract/plugins"

/** The built-in plugins as the backend will declare them in stage 2. */

type SampleManifest = PluginManifest & { pauses: string | null; startsOff?: boolean }

type Draft = Pick<SampleManifest, "key" | "label" | "description" | "contributes"> &
  Partial<Pick<SampleManifest, "requires" | "core" | "pauses" | "startsOff">>

const plugin = (draft: Draft): SampleManifest => ({
  version: "1.0.0",
  audience: "team",
  requires: [],
  core: false,
  pauses: null,
  ...draft,
})

export const MANIFESTS: SampleManifest[] = [
  plugin({
    key: "core",
    label: "Core",
    description: "Projects, deployments, settings and plugins",
    core: true,
    contributes: {
      menu: [
        { id: "core.projects", label: "Projects", order: 10 },
        { id: "core.activity", label: "Activity", order: 30 },
        { id: "core.settings", label: "Settings", order: 50 },
      ],
      project_tabs: [
        { id: "core.overview", label: "Overview", order: 10 },
        { id: "core.deployments", label: "Deployments", order: 20 },
        { id: "core.logs", label: "Logs", order: 30 },
        { id: "core.variables", label: "Variables", order: 60 },
        { id: "core.settings", label: "Settings", order: 70 },
      ],
      project_settings: [
        { id: "core.general", label: "General", order: 10 },
        { id: "core.git", label: "Git", order: 20, forGitApps: true },
        { id: "core.build", label: "Build", order: 30, forGitApps: true },
        { id: "core.health-check", label: "Health check", order: 40, forGitApps: true },
      ],
      team_settings: [
        { id: "core.general", label: "General", order: 10 },
        { id: "core.members", label: "Members", order: 20 },
        { id: "core.plugins", label: "Plugins", order: 30 },
      ],
      new_items: [
        { id: "core.project", label: "Project from Git", description: "Connect a repository and deploy it", order: 10 },
      ],
    },
  }),
  plugin({
    key: "domains",
    label: "Domains",
    description: "Custom domains, DNS records and certificates",
    contributes: {
      menu: [{ id: "domains.domains", label: "Domains", order: 20 }],
      project_tabs: [{ id: "domains.domains", label: "Domains", order: 50 }],
      new_items: [{ id: "domains.domain", label: "Domain", description: "Connect a domain you own", order: 20 }],
    },
  }),
  plugin({
    key: "mail",
    label: "Mail",
    description: "Mailboxes and forwarding on your domains",
    requires: ["domains"],
    contributes: {
      new_items: [{ id: "mail.mailbox", label: "Mailbox", description: "Create an address on your domain", order: 30 }],
    },
  }),
  plugin({
    key: "databases",
    label: "Databases",
    description: "Postgres, MySQL, MariaDB and Redis with backups",
    contributes: {
      project_settings: [{ id: "databases.backups", label: "Backups", order: 50 }],
      new_items: [
        { id: "databases.database", label: "Database", description: "Postgres, MySQL, MariaDB or Redis", order: 40 },
      ],
    },
  }),
  plugin({
    key: "analytics",
    label: "Analytics",
    description: "Visitors and top pages for each project",
    contributes: {
      project_tabs: [{ id: "analytics.analytics", label: "Analytics", order: 40 }],
      overview_cards: [{ id: "analytics.visitors", label: "Visitors", order: 10 }],
    },
  }),
  plugin({
    key: "uptime",
    label: "Uptime",
    description: "Checks your sites and alerts you when one is down",
    pauses: "Checks and alerts stop until you switch it on again.",
    contributes: {
      overview_cards: [{ id: "uptime.uptime", label: "Uptime", order: 20 }],
      project_settings: [{ id: "uptime.alerts", label: "Alerts", order: 60 }],
    },
  }),
  plugin({
    key: "errors",
    label: "Errors",
    description: "Collects crashes from your apps",
    contributes: { overview_cards: [{ id: "errors.errors", label: "Errors", order: 30 }] },
  }),
  plugin({
    key: "cron",
    label: "Cron jobs",
    description: "Runs tasks on a schedule",
    pauses: "Scheduled jobs stop running until you switch it on again.",
    contributes: { project_settings: [{ id: "cron.cron-jobs", label: "Cron jobs", order: 70 }] },
  }),
  plugin({
    key: "templates",
    label: "Templates",
    description: "Ready-made apps such as WordPress and Ghost",
    contributes: {
      new_items: [
        { id: "templates.template", label: "App from a template", description: "WordPress, Ghost and others", order: 50 },
      ],
    },
  }),
  plugin({
    key: "usage",
    label: "Usage and billing",
    description: "Plans, limits and what you use",
    contributes: { menu: [{ id: "usage.usage", label: "Usage", order: 40 }] },
  }),
  plugin({
    key: "storage",
    label: "File storage",
    description: "Space for uploads and large files",
    startsOff: true,
    contributes: {
      overview_cards: [{ id: "storage.storage", label: "File storage", order: 40 }],
      new_items: [{ id: "storage.storage", label: "File storage", description: "Space for uploads and media", order: 60 }],
    },
  }),
  plugin({
    key: "ai",
    label: "AI models",
    description: "Model access and spending limits for your apps",
    pauses: "Existing keys keep working and costing money.",
    startsOff: true,
    contributes: {
      project_settings: [{ id: "ai.ai-access", label: "AI access", order: 80 }],
      new_items: [
        { id: "ai.ai-access", label: "AI model access", description: "Create a key with a spending limit", order: 70 },
      ],
    },
  }),
  plugin({
    key: "addons",
    label: "Add-ons",
    description: "Cloudflare plans and other paid extras",
    contributes: { team_settings: [{ id: "addons.add-ons", label: "Add-ons", order: 40 }] },
  }),
]
