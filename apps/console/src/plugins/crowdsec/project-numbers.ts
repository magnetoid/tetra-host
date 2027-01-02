import type { NumberSource } from "@/components/project/number-source"
import { number } from "@/components/ui/totals"
import type { AttackSummary } from "@/contract/attacks"

import { attacksWord } from "./words"

/** Only on the projects that were attacked. */
export const projectNumbers: NumberSource<AttackSummary> = {
  onlyLine: true,
  path: (period) => `/console/security/attacks/summary?period=${period}`,
  numbers: ({ byProject }) => ({
    totals: [],
    rows: Object.fromEntries(Object.entries(byProject).map(([slug, { attacks }]) => [slug, {
      value: number.format(attacks), sort: attacks, phone: attacksWord(attacks),
    }])),
  }),
}
