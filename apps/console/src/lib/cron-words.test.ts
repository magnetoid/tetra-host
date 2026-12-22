import { expect, test } from "vitest"

import { cronWords } from "./cron-words"

test.each([
  ["* * * * *", "Every minute"],
  ["*/15 * * * *", "Every 15 minutes"],
  ["0 * * * *", "Every hour"],
  ["30 * * * *", "Every hour at 30 past"],
  ["0 10 * * *", "Every day at 10:00"],
  ["0 4 * * 1", "Every Monday at 04:00"],
  ["0 4 * * 7", "Every Sunday at 04:00"],
  ["15 8 * * 1-5", "Every weekday at 08:15"],
  ["0 3 1 * *", "On day 1 of every month at 03:00"],
])("%s reads as %s", (schedule, words) => {
  expect(cronWords(schedule)).toBe(words)
})

test.each(["0 3 1 6 *", "0 3,15 * * *", "61 3 * * *", "0 3 * *", "nonsense"])("%s is shown as written", (schedule) => {
  expect(cronWords(schedule)).toBeNull()
})
