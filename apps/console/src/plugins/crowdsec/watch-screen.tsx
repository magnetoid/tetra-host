import type { AttackWatch } from "@/contract/attacks"
import { api } from "@/lib/api-server"

import { WatchSwitch } from "./watch-switch"

/** Platform admin, Security: whether anybody watches for attacks. */
export async function WatchScreen() {
  const watch = await api<AttackWatch>("/admin/security")
  return (
    <section className="max-w-[640px]">
      <h2 className="mb-1.5 text-base font-semibold">Security</h2>
      <p className="mb-5 text-muted-foreground">
        CrowdSec reads the log of the router, recognises attacks and says which address is behind them. They show up on
        Security, for each team those on its own apps.
      </p>
      <WatchSwitch watch={watch} />
      <h3 className="mt-10 mb-1.5 font-semibold">Good to know</h3>
      <ul className="grid list-disc gap-1.5 pl-5 text-muted-foreground">
        <li>It only watches. Nobody is blocked.</li>
        <li>It runs in a container of its own, with at most 512 MB of memory and no access to Docker. Without it your apps work the same.</li>
        <li>Addresses of visitors stay on this server.</li>
        <li>Attacks are kept for 90 days.</li>
        <li>It sees the sites that go through the panel{"'"}s router. Others on this server aren{"'"}t watched yet.</li>
      </ul>
    </section>
  )
}
