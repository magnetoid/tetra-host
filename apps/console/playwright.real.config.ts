import { randomUUID } from "node:crypto"
import { chmodSync, existsSync, mkdirSync, mkdtempSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import path from "node:path"

import { defineConfig } from "@playwright/test"

const ROOT = path.join(__dirname, "../..")
const BACKEND = "http://127.0.0.1:8099"
const CONSOLE = "http://localhost:3101"
const CLASSIC = "http://127.0.0.1:3102"

// Playwright reads this file again in each worker, which must find the same values.
process.env.TETRA_TEST_PASSWORD ??= randomUUID()
process.env.TETRA_TEST_FOLDER ??= mkdtempSync(path.join(tmpdir(), "tetra-console-"))
process.env.TETRA_TEST_API ??= `${BACKEND}/api/v1`
process.env.TETRA_FAKE_MAILCOW_KEY ??= randomUUID()

const FOLDER = process.env.TETRA_TEST_FOLDER
const PYTHON = process.env.TETRA_PYTHON || path.join(ROOT, ".venv/bin/python")
const MAILCOW = "http://127.0.0.1:8098"

// The real Git, and a stand-in for Docker. Their settings are in files, because the panel doesn't
// pass its variables on to them.
const DOCKER = path.join(FOLDER, "docker")
const SETTINGS = path.join(FOLDER, "settings")
if (!existsSync(DOCKER)) {
  mkdirSync(path.join(SETTINGS, "git"), { recursive: true })
  writeFileSync(
    path.join(SETTINGS, "git/config"),
    `[url "file://${FOLDER}/git/acme/"]\n\tinsteadOf = https://github.com/acme/\n`,
  )
  writeFileSync(DOCKER, `#!/bin/sh\nTETRA_FAKE_DOCKER="${path.join(FOLDER, "docker-state")}" exec "${PYTHON}" "${path.join(__dirname, "e2e-real/fake-docker.py")}" "$@"\n`)
  chmodSync(DOCKER, 0o755)
}

/** The console against the real backend, with an empty database. Other ports and folders than a normal dev server. */
export default defineConfig({
  testDir: "./e2e-real",
  outputDir: "./test-results/real",
  globalTeardown: "./e2e-real/teardown.ts",
  // A platform switch is seen by every team.
  workers: 1,
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  timeout: 90_000,
  expect: { timeout: 20_000 },
  reporter: "list",
  use: {
    baseURL: CONSOLE,
    channel: "chrome",
    viewport: { width: 1280, height: 900 },
    trace: "retain-on-failure",
    // Nothing is still moving when a test looks. e2e/motion.spec.ts turns motion back on.
    contextOptions: { reducedMotion: "reduce" },
  },
  webServer: [
    {
      command: `"${PYTHON}" -I "${path.join(__dirname, "e2e-real/fake-mailcow.py")}" 8098`,
      env: { TETRA_FAKE_MAILCOW_KEY: process.env.TETRA_FAKE_MAILCOW_KEY },
      url: `${MAILCOW}/health`,
      reuseExistingServer: false,
    },
    {
      command: `"${PYTHON}" -m uvicorn app.main:app --port 8099 --log-level warning`,
      cwd: ROOT,
      env: {
        // Like development, without every SQL statement in the log.
        APP_ENV: "staging",
        BASE_URL: BACKEND,
        CONSOLE_URL: CONSOLE,
        APP_SECRET: randomUUID(),
        DATABASE_URL: `sqlite+aiosqlite:///${process.env.TETRA_TEST_FOLDER}/test.db`,
        SCHEDULER_ENABLED: "false",
        ENABLE_PROVIDER_ACTIONS: "true",
        APPS_BASE_DOMAIN: "apps.example",
        // The backend also plays the apps that health checks ask, under their own names.
        ALLOWED_HOSTS_RAW: "127.0.0.1,localhost,*.apps.example",
        DOCKER_BIN: DOCKER,
        DATABASE_BACKUP_DIR: path.join(FOLDER, "db-backups"),
        BACKUP_DIR: path.join(FOLDER, "backup-store"),
        BACKUP_WORK_DIR: path.join(FOLDER, "backup-work"),
        // Nothing real is written, however full this machine is.
        BACKUP_KEEP_FREE_GB: "0",
        XDG_CONFIG_HOME: SETTINGS,
        PLUGINS_DISABLED: "",
        ADMIN_BOOTSTRAP_EMAIL: "platform@tetra.example",
        ADMIN_BOOTSTRAP_PASSWORD: process.env.TETRA_TEST_PASSWORD,
        ADMIN_BOOTSTRAP_NAME: "Platform Admin",
        // One shared mail server for every team, played by a stand-in.
        MAILCOW_URL: MAILCOW,
        MAILCOW_API_KEY: process.env.TETRA_FAKE_MAILCOW_KEY,
        MAIL_WEBMAIL_URL: "https://webmail.mail.example",
        MAIL_HOSTNAME: "mx.mail.example",
      },
      url: `${BACKEND}/health`,
      reuseExistingServer: false,
    },
    {
      // Built, as on a server.
      command: "pnpm exec next build && pnpm exec next start --port 3101",
      env: {
        TETRA_SAMPLE_DATA: "", TETRA_NEXT_DIST_DIR: ".next-real", BACKEND_API_BASE_URL: process.env.TETRA_TEST_API,
        TETRA_CLASSIC_URL: CLASSIC,
      },
      url: `${CONSOLE}/auth/login`,
      reuseExistingServer: false,
      timeout: 400_000,
    },
    {
      // The dashboard from before this one, which this console passes on under /classic.
      command: "pnpm exec next build && pnpm exec next start --hostname 127.0.0.1 --port 3102",
      cwd: path.join(ROOT, "apps/web"),
      env: {
        NEXT_PUBLIC_BASE_PATH: "/classic", TETRA_NEXT_DIST_DIR: ".next-real", BACKEND_API_BASE_URL: process.env.TETRA_TEST_API,
      },
      url: `${CLASSIC}/classic/auth/login`,
      reuseExistingServer: false,
      timeout: 400_000,
    },
  ],
})
