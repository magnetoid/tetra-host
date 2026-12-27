import type { Metadata } from "next"
import { Geist, Geist_Mono } from "next/font/google"
import { cookies } from "next/headers"

import { build } from "@/lib/build"
import { THEME_COOKIE, normalizeTheme } from "@/lib/theme"

import "./globals.css"

const geistSans = Geist({ variable: "--font-geist", subsets: ["latin"] })
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] })

export const metadata: Metadata = {
  // Titles come from PageHeader and ProjectHeader, next to the heading they repeat.
  description: "Deploy and run your sites and apps.",
}

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  // Read on the server so the right theme is there on first paint.
  const theme = normalizeTheme((await cookies()).get(THEME_COOKIE)?.value)
  return (
    // An open page compares its build with the server's: see src/lib/may-read-again.ts.
    <html
      lang="en"
      data-theme={theme}
      data-build={build}
      className={`${geistSans.variable} ${geistMono.variable} antialiased`}
    >
      <body>{children}</body>
    </html>
  )
}
