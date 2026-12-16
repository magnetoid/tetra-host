/** Phases in which the app serves real people. Names come from next/constants. */
const PRODUCTION_PHASES = new Set(["phase-production-build", "phase-production-server"])

/** Invented data must never reach a real console, so refuse to build or start with it. */
export function assertSampleDataAllowed(phase: string, env: Record<string, string | undefined>): void {
  if (env.TETRA_SAMPLE_DATA === "1" && PRODUCTION_PHASES.has(phase)) {
    throw new Error("TETRA_SAMPLE_DATA is for development only. Unset it to build or start the console.")
  }
}
