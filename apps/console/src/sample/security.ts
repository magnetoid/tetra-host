import type { Security, SecurityCheck, SecurityFound, ToPutRight } from "@/contract/security"

import type { StoredProject } from "./store"

/** Deployed before each app had a network of its own. */
const ON_THE_SHARED_NETWORK = new Set(["field-notes"])

const SECRET_NAME = /PASSW(OR)?D|SECRET|TOKEN|(API|ACCESS|PRIVATE)_?KEY/i

/** As the backend answers `GET /console/projects/{slug}/security`. */
export function securityOf(project: StoredProject, email: string, secondStep: boolean): Security {
  const production = project.services.filter((s) => s.kind === "app" && s.env === "production")
  const page = (tab: string, app: string) => `/projects/${project.slug}/apps/${encodeURIComponent(app)}/${tab}`
  const check = (
    id: string, found: SecurityFound[], bad: [title: string, text: string], good: [title: string, text: string],
  ): SecurityCheck => {
    const [title, text] = found.length ? bad : good
    return { id, title, text, state: found.length ? "fix" : "ok", found }
  }
  const plain = Object.entries(project.variables).flatMap(([app, list]) =>
    list
      .filter((v) => !v.secret && v.value && !v.value.includes("${{") && SECRET_NAME.test(v.key))
      .map((v) => ({ name: v.key, detail: `in ${app}`, path: page("variables", app) })),
  )
  const checks = [
    check("server-access", [], ["", ""], [
      "No app can reach the server itself", "Apps have no control over Docker and no folders of the server.",
    ]),
    check(
      "network",
      ON_THE_SHARED_NETWORK.has(project.slug)
        ? production.map((s) => ({ name: s.name, detail: "", path: page("deployments", s.name) }))
        : [],
      [
        "Apps share a network with other apps",
        "Another app on it can open them past the router. Deploy them again to give each a network of its own. " +
          "An app from a template has to be installed again.",
      ],
      ["Each app has a network of its own", "Other apps can't open them past the router."],
    ),
    check(
      "variables", plain,
      ["Passwords and keys that everybody in the team can read", "Save them again as a secret. A secret is never shown again."],
      ["Passwords and keys are saved as secrets", "Nobody can read them in the panel once they are saved."],
    ),
    check(
      "people", secondStep ? [] : [{ name: email, detail: "you", path: "/account/profile" }],
      [
        "People who sign in with only a password",
        "They can change everything here. Each turns on two-factor sign-in in their own profile.",
      ],
      ["Owners and admins sign in with a second step", "A stolen password alone doesn't open this project."],
    ),
  ]
  return { checks: [...checks.filter((c) => c.state === "fix"), ...checks.filter((c) => c.state === "ok")] }
}

/** As the backend answers `GET /console/security`. */
export function toPutRight(projects: StoredProject[], email: string, secondStep: boolean): ToPutRight {
  const each = projects.map((project) => ({
    slug: project.slug, name: project.name, checks: securityOf(project, email, secondStep).checks.filter((c) => c.state !== "ok"),
  }))
  return {
    team: each[0]?.checks.filter((c) => c.id === "people") ?? [],
    projects: each.map((p) => ({ ...p, checks: p.checks.filter((c) => c.id !== "people") })).filter((p) => p.checks.length > 0),
  }
}
