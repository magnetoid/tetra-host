"use client"

import { useSearchParams } from "next/navigation"

import { Alert } from "@/components/ui/alert"
import { newsFromGitHub } from "@/lib/github-news"

/** How the trip to GitHub ended, after coming back. */
export function News() {
  const news = newsFromGitHub(useSearchParams().get("github"))
  return news && <Alert tone={news.tone} live="status" className="mb-5">{news.text}</Alert>
}
