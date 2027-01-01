import { csvAnswer } from "@/lib/csv-answer"

/** The audit log as a file. */
export const GET = (request: Request) =>
  csvAnswer(request, "/audit/export.csv", ["action", "actor", "account"], "audit-log.csv")
