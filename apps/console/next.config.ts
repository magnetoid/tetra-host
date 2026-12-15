import path from "node:path"

import type { NextConfig } from "next"

import { assertSampleDataAllowed } from "./src/lib/sample-guard"

export default function config(phase: string): NextConfig {
  assertSampleDataAllowed(phase, process.env)
  return {
    // Next would otherwise take the topmost folder with a lockfile, even one outside this repository.
    turbopack: { root: path.join(__dirname, "../..") },
    // The badge would sit on top of the account menu.
    devIndicators: false,
    // scripts/deploy.sh builds into a spare folder and switches only when the build succeeds.
    distDir: process.env.TETRA_NEXT_DIST_DIR || ".next",
  }
}
