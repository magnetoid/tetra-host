import { AuthPage } from "@/components/auth/auth-page"
import { ResetForm } from "@/components/auth/reset-form"

/** Where the link in the panel's email leads. What it carries comes after a #, which no server sees. */
export default function ResetPage() {
  return (
    <AuthPage title="Choose a new password">
      <ResetForm />
    </AuthPage>
  )
}
