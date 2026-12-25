"use client"

import { ArrowLeft, History, ShieldCheck } from "lucide-react"
import Link from "next/link"
import { usePathname } from "next/navigation"
import type { ReactNode } from "react"

import type { Capabilities } from "@/contract/plugins"
import { classicHref } from "@/lib/classic"
import { cn } from "@/lib/cn"

import { AccountMenu } from "./account-menu"
import { MainMenu } from "./main-menu"
import { MenuLink } from "./menu-link"

/** The menu on the left, or on top of a narrow screen. The same on every page, except that Platform admin has
 *  its own in place of the main one. `narrow` leaves only its icons. */
export function Rail({ capabilities, icons, narrow = false }: {
  capabilities: Capabilities; icons?: Record<string, ReactNode>; narrow?: boolean
}) {
  const pathname = usePathname()
  const { items, person, team } = capabilities
  const classic = classicHref("/dashboard")
  const isAdmin = person.role === "platform_admin"
  const inAdmin = isAdmin && /^\/admin(\/|$)/.test(pathname)
  return (
    <div
      className={cn(
        "flex flex-wrap items-center gap-x-2 gap-y-2.5 border-b border-border bg-sidebar px-4 py-3 wide:sticky wide:top-0 wide:h-screen wide:flex-col wide:flex-nowrap wide:items-stretch wide:gap-5 wide:border-r wide:border-b-0 wide:px-3 wide:py-4",
        narrow ? "wide:w-[65px]" : "wide:w-[212px]",
      )}
    >
      <Link href="/projects" className="mr-auto flex items-center gap-2.5 rounded-md px-2 font-semibold wide:mr-0">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" aria-hidden="true" className="size-[22px] shrink-0 text-primary">
          <path d="M12 2.5 22 19 2 19ZM12 2.5 14.5 22 22 19M14.5 22 2 19" />
        </svg>
        <span className={narrow ? "wide:sr-only" : undefined}>Tetra</span>
      </Link>
      <div className="order-last w-full min-w-0 wide:order-none">
        {inAdmin ? (
          <MainMenu
            key="admin" label="Platform admin" under="/admin" items={items.admin_sections}
            pathname={pathname} icons={icons} narrow={narrow}
          />
        ) : <MainMenu key="main" items={items.menu} pathname={pathname} icons={icons} narrow={narrow} />}
      </div>
      <div className="flex min-w-0 items-center gap-0.5 wide:mt-auto wide:flex-col wide:items-stretch wide:p-0.5">
        {classic && (
          <a
            href={classic} title={narrow ? "Classic dashboard" : undefined}
            className="flex items-center gap-2.5 rounded-md px-2.5 py-[7px] whitespace-nowrap text-muted-foreground hover:bg-accent"
          >
            <span className="hidden h-5 items-center wide:flex"><History aria-hidden="true" className="size-4 shrink-0" /></span>
            <span className={narrow ? "wide:sr-only" : undefined}>Classic dashboard</span>
          </a>
        )}
        {/* In the same place, so that one click leads in and one out. */}
        {isAdmin && (inAdmin
          ? <MenuLink href="/projects" label="Back to Projects" icon={<ArrowLeft aria-hidden="true" />} current={false} narrow={narrow} />
          : <MenuLink href="/admin" label="Platform admin" icon={<ShieldCheck aria-hidden="true" />} current={false} narrow={narrow} />
        )}
        {/* On a wide screen it is in the top right corner of the page. */}
        <div className="min-w-0 wide:hidden"><AccountMenu person={person} team={team} /></div>
      </div>
    </div>
  )
}
