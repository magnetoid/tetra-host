import { AuthPage } from "@/components/auth/auth-page"
import { ForgotForm } from "@/components/auth/forgot-form"
import { andThen, somewhere } from "@/lib/sso"

export default async function ForgotPage({ searchParams }: { searchParams: Promise<{ next?: string | string[] }> }) {
  const { next } = await searchParams
  return (
    <AuthPage title="Forgot your password?">
      <ForgotForm signIn={andThen("/auth/login", somewhere(next))} />
    </AuthPage>
  )
}
