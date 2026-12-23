import Link from "next/link"

import { AuthPage } from "@/components/auth/auth-page"
import { NewAccountForm } from "@/components/auth/new-account-form"

export default function RegisterPage() {
  return (
    <AuthPage title="Create an account">
      <p className="mb-6 text-muted-foreground">We look at every new team before it can start.</p>
      <NewAccountForm
        address="/api/session/register"
        button="Create account"
        fields={[
          { name: "org_name", label: "Team name", autoComplete: "organization", help: "Your company, or your own name." },
          { name: "email", label: "Email", type: "email", autoComplete: "username" },
          { name: "password", label: "Password", type: "password", autoComplete: "new-password", help: "At least 10 characters." },
        ]}
      />
      <p className="mt-6">
        Already have an account? <Link href="/auth/login" className="text-link underline">Sign in</Link>
      </p>
    </AuthPage>
  )
}
