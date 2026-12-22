const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

const number = (part: string, max: number) => (/^\d+$/.test(part) && Number(part) <= max ? Number(part) : null)
const clock = (hour: number, minute: number) => `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`

/** The common schedules in words, such as "Every day at 10:00". Null for any other, which is shown as written. */
export function cronWords(schedule: string): string | null {
  const parts = schedule.trim().split(/\s+/)
  if (parts.length !== 5) return null
  const [m, h, day, month, weekday] = parts
  if (month !== "*") return null
  if (parts.every((part) => part === "*")) return "Every minute"
  const every = /^\*\/(\d+)$/.exec(m)
  if (every && h === "*" && day === "*" && weekday === "*") return `Every ${every[1]} minutes`
  const minute = number(m, 59)
  if (minute === null) return null
  if (h === "*" && day === "*" && weekday === "*") return minute === 0 ? "Every hour" : `Every hour at ${minute} past`
  const hour = number(h, 23)
  if (hour === null) return null
  const at = clock(hour, minute)
  if (day === "*" && weekday === "*") return `Every day at ${at}`
  const weekdayNumber = number(weekday, 7)
  if (day === "*" && weekdayNumber !== null) return `Every ${DAYS[weekdayNumber % 7]} at ${at}`
  if (day === "*" && weekday === "1-5") return `Every weekday at ${at}`
  const dayNumber = number(day, 31)
  if (dayNumber !== null && dayNumber > 0 && weekday === "*") return `On day ${dayNumber} of every month at ${at}`
  return null
}
