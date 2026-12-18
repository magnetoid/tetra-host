import { placesFor } from "@/components/project/place-picker"
import type { DatabaseEngine } from "@/contract/databases"
import { api } from "@/lib/api-server"

import type { NewItemProps } from "../registry"
import { NewDatabaseForm } from "./new-database-form"

export async function NewDatabase({ project, env }: NewItemProps) {
  const [places, engines] = await Promise.all([placesFor(api, project), api<DatabaseEngine[]>("/databases/engines")])
  return <NewDatabaseForm {...places} env={env} engines={engines} />
}
