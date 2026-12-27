import { AuthPage } from "@/components/auth/auth-page"
import { ForgotForm } from "@/components/auth/forgot-form"

export default function ForgotPage() {
  return (
    <AuthPage title="Forgot your password?">
      <ForgotForm />
    </AuthPage>
  )
}
