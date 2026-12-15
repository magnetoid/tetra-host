import { redirect } from "next/navigation"

export function SettingsHome(): never {
  redirect("/settings/plugins")
}
