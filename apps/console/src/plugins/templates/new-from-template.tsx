import { placesFor } from "@/components/project/place-picker"
import type { AppTemplate } from "@/contract/templates"
import { api } from "@/lib/api-server"

import type { NewItemProps } from "../registry"
import { TemplatePicker } from "./template-picker"

export async function NewFromTemplate({ project, env }: NewItemProps) {
  const [places, catalog] = await Promise.all([placesFor(api, project), api<AppTemplate[]>("/apps/catalog")])
  return <TemplatePicker {...places} env={env} catalog={catalog} />
}
