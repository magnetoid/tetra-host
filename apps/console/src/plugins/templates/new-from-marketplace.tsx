import { redirect } from "next/navigation"

import type { NewItemProps } from "../registry"
import { marketplaceLink } from "./address"

/** "+ New" leads to the marketplace, with the project already chosen. */
export async function NewFromMarketplace({ project, env }: NewItemProps): Promise<never> {
  redirect(marketplaceLink({ project, env }))
}
