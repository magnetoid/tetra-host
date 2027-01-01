import { NARROWS } from "@/contract/analytics"
import { csvAnswer } from "@/lib/csv-answer"

/** What Analytics shows, as a file. */
export const GET = (request: Request) =>
  csvAnswer(request, "/console/analytics/report.csv", ["period", "project", "app", ...NARROWS], "analytics.csv")
