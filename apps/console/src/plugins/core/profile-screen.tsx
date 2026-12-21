import { SettingsForm } from "@/components/project/settings-form"
import type { Me } from "@/contract/account"
import { api } from "@/lib/api-server"

export async function ProfileScreen() {
  const me = await api<Me>("/auth/me")
  return (
    <section>
      <h2 className="mb-[18px] text-base font-semibold">Profile</h2>
      <SettingsForm
        path="/account"
        sendAll
        fields={[
          { name: "full_name", label: "Name" },
          { name: "email", label: "Email", type: "email", help: "You sign in with it, and mail from the panel goes there." },
        ]}
        values={{ full_name: me.full_name, email: me.email }}
      />
    </section>
  )
}
