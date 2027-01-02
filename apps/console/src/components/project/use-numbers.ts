"use client"

import { useEffect, useRef, useState } from "react"

import type { ArrivedColumn, NumberColumn, Numbers } from "./number-source"

type Answer = { period: string; asked: number; numbers: Numbers | null }

/**
 * The columns with the newest numbers that are here. Those of the last reading stay until the next ones come.
 *
 * React's `use` would do with less, but it holds back all of a page that is read again until every promise in it is
 * kept: a new state of a deployment would wait for the numbers.
 */
export function useNumbers(columns: NumberColumn[], period: string): ArrivedColumn[] {
  const [answers, setAnswers] = useState<Record<string, Answer>>({})
  const asked = useRef(0)
  useEffect(() => {
    const mine = ++asked.current
    const arrive = (segment: string, numbers: Numbers | null) => setAnswers((had) => (
      had[segment]?.asked > mine ? had : { ...had, [segment]: { period, asked: mine, numbers } }
    ))
    for (const { segment, numbers } of columns) numbers.then((n) => arrive(segment, n), () => arrive(segment, null))
  }, [columns, period])
  return columns.map(({ segment, label, onlyLine }) => ({
    segment, label, onlyLine, numbers: answers[segment]?.period === period ? answers[segment].numbers : undefined,
  }))
}
