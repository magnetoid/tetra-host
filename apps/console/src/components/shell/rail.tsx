"use client"

import Link from "next/link"
import { usePathname } from "next/navigation"

import type { Capabilities } from "@/contract/plugins"
import { classicHref } from "@/lib/classic"

import { AccountMenu } from "./account-menu"
import { MainMenu } from "./main-menu"

/** The menu on the left, or on top of a narrow screen. The same on every page. */
export function Rail({ capabilities }: { capabilities: Capabilities }) {
  const pathname = usePathname()
  const { items, person, team } = capabilities
  const classic = classicHref(person.role === "platform_admin" ? "/super-admin" : "/dashboard")
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-2.5 border-b border-border bg-sidebar px-4 py-3 wide:sticky wide:top-0 wide:h-screen wide:flex-col wide:flex-nowrap wide:items-stretch wide:gap-5 wide:border-r wide:border-b-0 wide:px-3 wide:py-4">
      <Link href="/projects" className="mr-auto flex items-center gap-2.5 rounded-md px-2 font-semibold wide:mr-0">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" aria-hidden="true" className="size-[22px] text-primary">
          <path d="M12 2.5 22 19 2 19ZM12 2.5 14.5 22 22 19M14.5 22 2 19" />
        </svg>
        Tetra
      </Link>
      <div className="order-last w-full min-w-0 wide:order-none">
        <MainMenu items={items.menu} pathname={pathname} />
      </div>
      <div className="flex min-w-0 items-center gap-0.5 wide:mt-auto wide:flex-col wide:items-stretch">
        {classic && (
          <a href={classic} className="rounded-md px-2.5 py-[7px] whitespace-nowrap text-muted-foreground hover:bg-accent">
            Classic dashboard
          </a>
        )}
        {person.role === "platform_admin" && (
          <Link
            href="/admin"
            aria-current={pathname.startsWith("/admin") ? "page" : undefined}
            className="rounded-md px-2.5 py-[7px] whitespace-nowrap hover:bg-accent aria-[current]:bg-selected aria-[current]:font-medium"
          >
            Platform admin
          </Link>
        )}
        <AccountMenu person={person} team={team} />
      </div>
    </div>
  )
}
