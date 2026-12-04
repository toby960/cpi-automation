import { useEffect } from 'react'

export const APP_TITLE = 'Construction Ops'

/** Sets document.title to "<page> | Construction Ops" (UI-06). */
export function usePageTitle(title: string | null | undefined) {
  useEffect(() => {
    if (title) document.title = `${title} | ${APP_TITLE}`
  }, [title])
}
