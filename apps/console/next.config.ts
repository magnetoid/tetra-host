import path from "node:path"

import type { NextConfig } from "next"

import { classicRedirects, classicRewrites } from "./src/lib/classic"
import { movedRedirects } from "./src/lib/moved"
import { assertSampleDataAllowed } from "./src/lib/sample-guard"

export default function config(phase: string): NextConfig {
  assertSampleDataAllowed(phase, process.env)
  const classic = process.env.TETRA_CLASSIC_URL
  return {
    // Next would otherwise take the topmost folder with a lockfile, even one outside this repository.
    turbopack: { root: path.join(__dirname, "../..") },
    // The badge would sit on top of the account menu.
    devIndicators: false,
    // scripts/deploy.sh builds into a spare folder and switches only when the build succeeds.
    distDir: process.env.TETRA_NEXT_DIST_DIR || ".next",
    // The dashboard from before this one, under /classic. See src/lib/classic.ts.
    env: { NEXT_PUBLIC_CLASSIC: classic ? "1" : "" },
    rewrites: async () => classicRewrites(classic),
    redirects: async () => [...movedRedirects(), ...classicRedirects(classic)],
    // Build logs there stay open, and can be quiet for longer than the usual 30 seconds.
    experimental: { proxyTimeout: 60 * 60 * 1000 },
  }
}
