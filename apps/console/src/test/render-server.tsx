import { render } from "@testing-library/react"
import { Children, cloneElement, Fragment, isValidElement, type ReactElement, type ReactNode } from "react"

type AnyElement = ReactElement<Record<string, unknown> & { children?: ReactNode }>

/** Run async server components, which a browser can't, and keep everything else as it is. */
async function settle(node: ReactNode): Promise<ReactNode> {
  if (Array.isArray(node)) {
    return Promise.all(
      Children.toArray(node).map(async (child, i) => <Fragment key={i}>{await settle(child)}</Fragment>),
    )
  }
  if (!isValidElement(node)) return node
  const { type, props } = node as AnyElement
  if (typeof type === "function" && type.constructor.name === "AsyncFunction") {
    return settle(await (type as (p: unknown) => Promise<ReactNode>)(props))
  }
  const settled: Record<string, ReactNode> = {}
  for (const [name, value] of Object.entries(props)) {
    if (name === "children" || isValidElement(value)) settled[name] = await settle(value as ReactNode)
  }
  return cloneElement(node as AnyElement, settled)
}

export async function renderServer(node: ReactNode) {
  return render(<>{await settle(node)}</>)
}
